"""Command line entry point: `python -m ml`.

Two subcommands:

    python -m ml backtest    --email <sim login>
    python -m ml alerts      --email <sim login>
    python -m ml maintenance --email <sim login>
    python -m ml staleness   --email <sim login>
    python -m ml estimate    --email <sim login>
    python -m ml score       --email <sim login>

`backtest` measures the models against each other on held-out history and
prints the comparison. `alerts` fits the chosen model on all history,
projects each machine forward to its stockout, and raises alerts.
`maintenance` (M7) compares each machine's recent sensor behaviour with
its own earlier norm and raises alerts for the ones drifting.
`staleness` (M11) flags manual locations that have recorded nothing for
longer than they usually go — the shopkeeper who is selling but not
writing it down.

Run the simulator first to have any history to work with — it prints the
login it created.
"""

import argparse
import datetime
import sys

from ml.alerts import (
    ALERT_TYPE,
    MAINTENANCE_ALERT_TYPE,
    alerts_to_raise,
    maintenance_alerts_to_raise,
    project_stockout,
)
from ml.backtest import backtest
from ml.client import DEFAULT_BASE_URL, ForecastingClient
from ml.data import build_demand_series, parse_moment
from ml.estimate import Basis, estimate_position
from ml.maintenance import MONITORED_SENSORS, assess_machine
from ml.models import (
    GradientBoostingForecaster,
    SeasonalAverageForecaster,
    default_forecasters,
)
from ml.staleness import (
    STALENESS_ALERT_TYPE,
    assess_location,
    staleness_alerts_to_raise,
)

SIMULATOR_PASSWORD = "simulated-hardware-1"

MODELS = {
    "seasonal_average": SeasonalAverageForecaster,
    "gradient_boosting": GradientBoostingForecaster,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ml", description="Demand forecasting for SmartStock AI."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--email", required=True,
        help="Login to read history from. The simulator prints one per run.",
    )
    parser.add_argument("--password", default=SIMULATOR_PASSWORD)
    parser.add_argument("--tenant-id", default=None)
    parser.add_argument(
        "--history-days", type=int, default=14,
        help="How far back to read the ledger (default 14).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    back = sub.add_parser("backtest", help="Compare models on held-out history.")
    back.add_argument(
        "--test-hours", type=int, default=24,
        help="Hours held back for testing (default 24).",
    )

    alerts = sub.add_parser("alerts", help="Forecast and raise low-stock alerts.")
    alerts.add_argument(
        "--model", choices=sorted(MODELS), default="seasonal_average",
        help="Model to forecast with (default seasonal_average).",
    )
    alerts.add_argument(
        "--horizon-hours", type=int, default=24,
        help="How far ahead to look for a stockout (default 24).",
    )
    alerts.add_argument(
        "--include-info", action="store_true",
        help="Also raise low-urgency alerts for stockouts beyond 12 hours.",
    )
    alerts.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be raised without writing anything.",
    )

    maintenance = sub.add_parser(
        "maintenance", help="Detect drifting sensors and raise maintenance alerts."
    )
    maintenance.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be raised without writing anything.",
    )

    staleness = sub.add_parser(
        "staleness",
        help="Flag manual locations that have gone quiet for longer than usual.",
    )
    staleness.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be raised without writing anything.",
    )

    estimate = sub.add_parser(
        "estimate",
        help="Estimate what manual locations actually have left.",
    )
    estimate.add_argument(
        "--method", choices=("since_count", "flat_rate", "seasonal"),
        default="seasonal",
        help="Estimator to run (default seasonal). since_count is the naive floor.",
    )
    estimate.add_argument(
        "--dry-run", action="store_true",
        help="Print the estimates without writing anything.",
    )

    sub.add_parser(
        "score",
        help="Score the estimators against physical counts (M11 step 5).",
    )
    return parser


def _connect(args: argparse.Namespace) -> ForecastingClient:
    client = ForecastingClient(base_url=args.base_url)
    if not client.health():
        raise SystemExit(
            f"Backend not reachable at {args.base_url}. Start Postgres and "
            "the API first."
        )
    client.login(args.email, args.password, args.tenant_id)
    return client


def _load_series(client: ForecastingClient, history_days: int):
    until = datetime.datetime.now(datetime.timezone.utc)
    since = until - datetime.timedelta(days=history_days)
    sales = client.sales_history(since, until)
    if not sales:
        raise SystemExit(
            "No sales in the ledger for that window. Run the simulator first."
        )
    # Sales alone are censored by stockouts; adding back what could not
    # be served is what makes this demand rather than sales.
    unmet = client.unmet_demand(since, until)
    series = build_demand_series(sales, start=since, end=until, unmet=unmet)
    return series, len(sales), sum(int(row["units"]) for row in unmet)


def run_backtest(args: argparse.Namespace) -> int:
    with _connect(args) as client:
        series, sale_rows, unmet_units = _load_series(client, args.history_days)

    print(f"sale rows          {sale_rows}")
    print(f"unmet units added  {unmet_units}")
    try:
        report = backtest(
            series, test_buckets=args.test_hours, forecasters=default_forecasters()
        )
    except ValueError as error:
        print(f"Cannot backtest: {error}", file=sys.stderr)
        return 1

    print(report.render())
    if unmet_units == 0:
        print()
        print(
            "Note: no unmet-demand rows in this window. Either nothing ran "
            "out, or whatever produced this history predates POST "
            "/unmet-demand — in which case the series is still censored by "
            "stockouts and these numbers flatter the models."
        )
    return 0


def run_alerts(args: argparse.Namespace) -> int:
    with _connect(args) as client:
        series, _sale_rows, _unmet = _load_series(client, args.history_days)
        machines = {m["id"]: m for m in client.machines()}
        products = {p["id"]: p for p in client.products()}

        # Units on hand per machine and product, summed over batches.
        on_hand: dict[tuple[str, str], float] = {}
        for row in client.stock():
            key = (row["machine_id"], row["product_id"])
            on_hand[key] = on_hand.get(key, 0.0) + row["quantity"]

        model_class = MODELS[args.model]
        now = datetime.datetime.now(datetime.timezone.utc).replace(
            minute=0, second=0, microsecond=0
        )
        horizon = [
            now + datetime.timedelta(hours=h) for h in range(args.horizon_hours)
        ]

        projections = []
        for key, demand_series in series.items():
            model = model_class().fit(demand_series)
            forecast = model.predict(horizon)
            machine = machines.get(key.machine_id, {})
            product = products.get(key.product_id, {})
            projections.append(
                project_stockout(
                    machine_id=key.machine_id,
                    product_id=key.product_id,
                    machine_name=machine.get("name", key.machine_id[:8]),
                    product_sku=product.get("sku", key.product_id[:8]),
                    units_on_hand=on_hand.get((key.machine_id, key.product_id), 0.0),
                    forecast=forecast,
                    start=now,
                )
            )

        already_open = client.open_alerts(alert_type=ALERT_TYPE)
        wanted = alerts_to_raise(
            projections, already_open, include_info=args.include_info
        )

        print(f"model              {args.model}")
        print(f"series             {len(projections)}")
        print(f"already open       {len(already_open)}")
        print()
        for projection in sorted(
            projections,
            key=lambda p: (p.hours_until_empty is None, p.hours_until_empty or 0.0),
        ):
            hours = projection.hours_until_empty
            when = "beyond horizon" if hours is None else f"{hours:5.1f}h"
            print(
                f"  {projection.machine_name:<10} {projection.product_sku:<12} "
                f"on hand {projection.units_on_hand:6.0f}  empties in {when}"
            )

        print()
        if not wanted:
            print("No new alerts to raise.")
            return 0

        for alert in wanted:
            if args.dry_run:
                print(f"  would raise [{alert['severity']}] {alert['message']}")
            else:
                client.create_alert(alert)
                print(f"  raised [{alert['severity']}] {alert['message']}")

    return 0


def run_maintenance(args: argparse.Namespace) -> int:
    with _connect(args) as client:
        until = datetime.datetime.now(datetime.timezone.utc)
        since = until - datetime.timedelta(days=args.history_days)

        reports = []
        for machine in client.machines():
            readings = client.sensor_history(machine["id"], since, until)
            if not readings:
                continue
            reports.append(assess_machine(machine["id"], machine["name"], readings))

        print(f"machines assessed  {len(reports)}")
        print(f"monitored sensors  {', '.join(MONITORED_SENSORS)}")
        print()
        for report in sorted(
            reports,
            key=lambda r: -abs(r.worst.shift_z) if r.worst else 0.0,
        ):
            worst = report.worst
            flag = report.severity or "ok"
            detail = worst.describe() if worst else "no drift detected"
            print(f"  {report.machine_name:<10} {flag:<8} {detail}")

        already_open = client.open_alerts(alert_type=MAINTENANCE_ALERT_TYPE)
        wanted = maintenance_alerts_to_raise(reports, already_open)

        print()
        if not wanted:
            print("No new maintenance alerts to raise.")
            return 0

        for alert in wanted:
            if args.dry_run:
                print(f"  would raise [{alert['severity']}] {alert['message']}")
            else:
                client.create_alert(alert)
                print(f"  raised [{alert['severity']}] {alert['message']}")
    return 0


def run_staleness(args: argparse.Namespace) -> int:
    with _connect(args) as client:
        until = datetime.datetime.now(datetime.timezone.utc)
        since = until - datetime.timedelta(days=args.history_days)

        manual = [
            machine
            for machine in client.machines()
            if machine.get("tracking_mode") == "manual"
        ]
        if not manual:
            print("No manual locations. A location that reports itself going")
            print("quiet is a broken device — that is `maintenance`, not this.")
            return 0

        rows = client.ledger_history(since, until)
        by_machine: dict[str, list[datetime.datetime]] = {}
        for row in rows:
            # parse_moment, not fromisoformat: the API returns naive
            # timestamps and everything else here is UTC-aware, so the
            # raw parse produces datetimes that cannot be compared with
            # `now` at all.
            by_machine.setdefault(row["machine_id"], []).append(
                parse_moment(row["occurred_at"])
            )

        reports = [
            assess_location(
                machine["id"],
                machine["name"],
                by_machine.get(machine["id"], []),
                until,
            )
            for machine in manual
        ]

        print(f"manual locations   {len(reports)}")
        print(f"ledger rows read   {len(rows)}")
        print()
        for report in sorted(
            reports, key=lambda r: -(r.hours_since_last or 0.0)
        ):
            flag = report.severity or "ok"
            print(f"  {report.machine_name:<12} {flag:<8} {report.describe()}")

        already_open = client.open_alerts(alert_type=STALENESS_ALERT_TYPE)
        wanted = staleness_alerts_to_raise(reports, already_open)

        print()
        if not wanted:
            print("No new recording-gap alerts to raise.")
            return 0

        for alert in wanted:
            if args.dry_run:
                print(f"  would raise [{alert['severity']}] {alert['message']}")
            else:
                client.create_alert(alert)
                print(f"  raised [{alert['severity']}] {alert['message']}")
    return 0


def _latest_check_per_position(checks: list[dict]) -> dict[tuple[str, str], dict]:
    """The most recent physical count for each position and product.

    A count is the only number nobody had to remember to write down, so
    it is the strongest starting point an estimate can have.
    """
    latest: dict[tuple[str, str], dict] = {}
    for check in checks:
        key = (check["storage_position_id"], check["product_id"])
        seen = latest.get(key)
        if seen is None or check["checked_at"] > seen["checked_at"]:
            latest[key] = check
    return latest


def run_estimate(args: argparse.Namespace) -> int:
    with _connect(args) as client:
        now = datetime.datetime.now(datetime.timezone.utc)
        since = now - datetime.timedelta(days=args.history_days)

        manual = {
            machine["id"]: machine
            for machine in client.machines()
            if machine.get("tracking_mode") == "manual"
        }
        if not manual:
            print("No manual locations — nothing to estimate.")
            return 0

        products = {p["id"]: p for p in client.products()}
        checks = _latest_check_per_position(client.stock_checks())

        # Recorded sales per position and product, and what the ledger
        # currently claims is there.
        sales: dict[tuple[str, str], list[tuple[datetime.datetime, float]]] = {}
        arrivals: dict[tuple[str, str], list[tuple[datetime.datetime, float]]] = {}
        for row in client.ledger_history(since, now):
            if row["machine_id"] not in manual or not row["storage_position_id"]:
                continue
            key = (row["storage_position_id"], row["product_id"])
            quantity = float(row["quantity"])
            moment = parse_moment(row["occurred_at"])
            if row["type"] == "sale":
                sales.setdefault(key, []).append((moment, abs(quantity)))
            elif quantity > 0:
                # A delivery. Recorded even where sales are not, so it
                # has to be added back or every estimate goes stale the
                # moment a shelf is refilled.
                arrivals.setdefault(key, []).append((moment, quantity))

        recorded: dict[tuple[str, str], float] = {}
        positions: dict[tuple[str, str], str] = {}
        for row in client.stock():
            if row["machine_id"] not in manual:
                continue
            key = (row["storage_position_id"], row["product_id"])
            recorded[key] = recorded.get(key, 0.0) + float(row["quantity"])
            positions[key] = row["machine_id"]

        estimates = []
        skipped = 0
        for key, machine_id in positions.items():
            position_id, product_id = key
            check = checks.get(key)
            if check is not None:
                basis = Basis(
                    units=float(check["counted_units"]),
                    at=parse_moment(check["checked_at"]),
                    check_id=check["id"],
                )
            else:
                # Never counted: start from the ledger and record that
                # it did. Weaker, because the ledger is exactly what
                # drifts — the estimate can only say how much *more* has
                # gone since, not correct what was already wrong.
                basis = Basis(units=recorded[key], at=since, check_id=None)
            additions = sum(
                units
                for moment, units in arrivals.get(key, [])
                if moment >= basis.at
            )
            estimate = estimate_position(
                machine_id=machine_id,
                storage_position_id=position_id,
                product_id=product_id,
                machine_name=manual[machine_id]["name"],
                product_sku=products.get(product_id, {}).get("sku", product_id[:8]),
                basis=basis,
                recorded=recorded[key],
                sales=sales.get(key, []),
                history_start=since,
                now=now,
                additions=additions,
                method=args.method,
            )
            if estimate is None:
                skipped += 1
                continue
            estimates.append(estimate)

        print(f"method             {args.method}")
        print(f"manual locations   {len(manual)}")
        print(f"positions          {len(positions)}")
        print(f"no history yet     {skipped}")
        print()
        for estimate in sorted(estimates, key=lambda e: -e.drift):
            flag = "COUNT" if estimate.worth_counting else "ok   "
            print(
                f"  {flag} {estimate.machine_name:<12} {estimate.product_sku:<12} "
                f"{estimate.describe()}"
            )

        if not estimates:
            print("Nothing estimable yet — no recorded sales at manual locations.")
            return 0

        print()
        for estimate in estimates:
            if args.dry_run:
                continue
            client.create_stock_estimate(
                {
                    "machine_id": estimate.machine_id,
                    "storage_position_id": estimate.storage_position_id,
                    "product_id": estimate.product_id,
                    "estimated_units": round(estimate.estimated, 3),
                    "lower_units": round(estimate.lower, 3),
                    "upper_units": round(estimate.upper, 3),
                    "based_on_check_id": estimate.basis.check_id,
                    "hours_since_basis": estimate.hours_since_basis,
                    "method": estimate.method,
                }
            )
        if args.dry_run:
            print(f"Dry run — {len(estimates)} estimate(s) not written.")
        else:
            print(f"Wrote {len(estimates)} estimate(s).")
    return 0


def run_score(args: argparse.Namespace) -> int:
    """Score the estimators against physical counts.

    A proper held-out test, in time order. For each position the most
    recent count is the ground truth; the count before it is the basis;
    only ledger rows dated before the truth count are allowed in. So
    every method is answering "what is on this shelf right now?" without
    having seen the answer — which is the only version of the question
    worth measuring.

    The `records` row is not a model. It is what the app would tell you
    today with no estimator at all, and it is the number that actually
    has to be beaten.
    """
    with _connect(args) as client:
        now = datetime.datetime.now(datetime.timezone.utc)
        since = now - datetime.timedelta(days=args.history_days)

        manual = {
            machine["id"]: machine
            for machine in client.machines()
            if machine.get("tracking_mode") == "manual"
        }
        products = {p["id"]: p for p in client.products()}

        checks: dict[tuple[str, str], list[dict]] = {}
        for check in client.stock_checks():
            if check["machine_id"] not in manual:
                continue
            key = (check["storage_position_id"], check["product_id"])
            checks.setdefault(key, []).append(check)

        ledger: dict[tuple[str, str], list[dict]] = {}
        for row in client.ledger_history(since, now):
            if row["machine_id"] not in manual or not row["storage_position_id"]:
                continue
            key = (row["storage_position_id"], row["product_id"])
            ledger.setdefault(key, []).append(row)

        methods = ("since_count", "flat_rate", "seasonal")
        errors: dict[str, list[float]] = {m: [] for m in methods}
        errors["records"] = []
        prompts: dict[str, list[bool]] = {m: [] for m in methods}
        real_drift: list[float] = []
        scored = 0

        for key, position_checks in checks.items():
            ordered = sorted(position_checks, key=lambda c: c["checked_at"])
            if len(ordered) < 2:
                continue
            truth, basis_check = ordered[-1], ordered[-2]
            truth_at = parse_moment(truth["checked_at"])
            actual = float(truth["counted_units"])

            rows = ledger.get(key, [])
            recorded = sum(
                float(row["quantity"])
                for row in rows
                if parse_moment(row["occurred_at"]) <= truth_at
            )
            sales = [
                (parse_moment(row["occurred_at"]), abs(float(row["quantity"])))
                for row in rows
                if row["type"] == "sale" and parse_moment(row["occurred_at"]) < truth_at
            ]
            if not sales:
                continue

            # Stock recorded as arriving between the two counts. A
            # delivery is written down even where sales are not.
            basis_at = parse_moment(basis_check["checked_at"])
            additions = sum(
                float(row["quantity"])
                for row in rows
                if float(row["quantity"]) > 0
                and basis_at <= parse_moment(row["occurred_at"]) <= truth_at
            )

            position_id, product_id = key
            machine_id = rows[0]["machine_id"]
            errors["records"].append(abs(recorded - actual))
            real_drift.append(abs(recorded - actual))

            for method in methods:
                estimate = estimate_position(
                    machine_id=machine_id,
                    storage_position_id=position_id,
                    product_id=product_id,
                    machine_name=manual[machine_id]["name"],
                    product_sku=products.get(product_id, {}).get("sku", ""),
                    basis=Basis(
                        units=float(basis_check["counted_units"]),
                        at=parse_moment(basis_check["checked_at"]),
                        check_id=basis_check["id"],
                    ),
                    recorded=recorded,
                    sales=sales,
                    history_start=since,
                    now=truth_at,
                    additions=additions,
                    method=method,
                )
                if estimate is None:
                    continue
                errors[method].append(abs(estimate.estimated - actual))
                prompts[method].append(estimate.worth_counting)
            scored += 1

        if not scored:
            print("Nothing to score: needs two physical counts and some")
            print("recorded sales at a manual location. Run:")
            print("  python -m simulator --kirana --ticks 1344")
            return 1

        print(f"positions scored   {scored}")
        print(f"history days       {args.history_days}")
        print(f"mean real drift    {sum(real_drift) / len(real_drift):6.2f} units")
        print()
        print(f"  {'method':<14} {'MAE':>8}  {'vs records':>11}  prompts")

        records_mae = sum(errors["records"]) / len(errors["records"])
        for name in ("records", *methods):
            values = errors[name]
            if not values:
                continue
            mae = sum(values) / len(values)
            skill = (
                "  (baseline)"
                if name == "records"
                else f"{(records_mae - mae) / records_mae:+10.1%}"
            )
            flagged = prompts.get(name, [])
            share = f"{sum(flagged)}/{len(flagged)}" if flagged else "-"
            print(f"  {name:<14} {mae:8.2f}  {skill}  {share}")

        print()
        print(
            "MAE is in the product's own units (kg here), not a percentage:\n"
            "a percentage divides by the actual, and a nearly-empty shelf\n"
            "would give an enormous error for being wrong by half a kilo."
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "backtest":
        return run_backtest(args)
    if args.command == "maintenance":
        return run_maintenance(args)
    if args.command == "staleness":
        return run_staleness(args)
    if args.command == "estimate":
        return run_estimate(args)
    if args.command == "score":
        return run_score(args)
    return run_alerts(args)


if __name__ == "__main__":
    raise SystemExit(main())
