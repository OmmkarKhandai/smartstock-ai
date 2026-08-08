"""Command line entry point: `python -m simulator`.

Run the backend first (docker compose up -d, then uvicorn), then:

    python -m simulator --ticks 96 --seed 20260808

Everything the run does goes through the HTTP API, so a fresh tenant is
created each time and nothing existing is touched.
"""

import argparse
import datetime
import sys

from simulator.client import DEFAULT_BASE_URL, ApiError, SmartStockClient
from simulator.config import SimulationConfig
from simulator.runner import run_simulation
from simulator.scenario import seed_world


def build_parser() -> argparse.ArgumentParser:
    defaults = SimulationConfig()
    parser = argparse.ArgumentParser(
        prog="python -m simulator",
        description="Drive the SmartStock API with a simulated hardware fleet.",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--seed", type=int, default=defaults.seed,
        help="Same seed, same run. Change it for a different fleet and demand.",
    )
    parser.add_argument(
        "--ticks", type=int, default=defaults.ticks,
        help=f"Number of simulated ticks (default {defaults.ticks}).",
    )
    parser.add_argument(
        "--tick-minutes", type=int, default=defaults.tick_minutes,
        help="Simulated minutes per tick. The clock is simulated, so a "
             "week of history takes seconds to generate.",
    )
    parser.add_argument("--vending-machines", type=int, default=defaults.vending_machines)
    parser.add_argument("--smart-shelves", type=int, default=defaults.smart_shelves)
    parser.add_argument("--warehouses", type=int, default=defaults.warehouses)
    parser.add_argument(
        "--failing-fraction", type=float, default=defaults.failing_fraction,
        help="Share of machines given a degrading component (0.0-1.0).",
    )
    parser.add_argument("--quiet", action="store_true", help="Only print the summary.")
    return parser


def config_from_args(args: argparse.Namespace) -> SimulationConfig:
    return SimulationConfig(
        seed=args.seed,
        ticks=args.ticks,
        tick_minutes=args.tick_minutes,
        vending_machines=args.vending_machines,
        smart_shelves=args.smart_shelves,
        warehouses=args.warehouses,
        failing_fraction=args.failing_fraction,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = config_from_args(args)

    with SmartStockClient(base_url=args.base_url) as client:
        if not client.health():
            print(
                f"Backend not reachable at {args.base_url}.\n"
                "Start Postgres (docker compose up -d) and the API "
                "(cd backend && uvicorn app.main:app) first.",
                file=sys.stderr,
            )
            return 1

        try:
            world = seed_world(client, config)
        except ApiError as error:
            print(f"Could not seed the simulation: {error}", file=sys.stderr)
            return 1

        span = datetime.timedelta(minutes=config.tick_minutes * config.ticks)
        print(f"Tenant   {world.tenant_id}")
        print(f"Login    {world.email}")
        print(
            f"Fleet    {len(world.fleet)} machines "
            f"({len(world.sales_machines)} selling), seed {config.seed}"
        )
        print(f"Span     {span} of simulated time in {config.ticks} ticks")

        def report(tick: int, moment: datetime.datetime, stats) -> None:
            if args.quiet or tick % 24 != 0:
                return
            print(
                f"  tick {tick:>4}  {moment:%Y-%m-%d %H:%M}  "
                f"sold {stats.sold:>5}  lost {stats.lost_to_stockout:>4}  "
                f"restocks {stats.restocks:>3}"
            )

        try:
            stats = run_simulation(client, world, config, on_tick=report)
        except ApiError as error:
            print(f"Simulation stopped: {error}", file=sys.stderr)
            return 1

    print()
    print(f"Ticks                {stats.ticks}")
    print(f"Demanded             {stats.demanded}")
    print(f"Sold                 {stats.sold}")
    print(f"Lost to stockout     {stats.lost_to_stockout}")
    print(f"Service level        {stats.service_level:.1%}")
    print(f"Restocking runs      {stats.restocks}")
    print(f"Warehouse deliveries {stats.warehouse_replenishments}")
    print(f"Sensor readings      {stats.readings}")
    print(f"Failing machines     {', '.join(stats.failing_machines) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
