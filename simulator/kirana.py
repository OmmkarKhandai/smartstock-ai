"""A simulated kirana shop, where the records are wrong on purpose.

M11 step 5. The vending simulation in `runner.py` produces a ledger that
is *true*: every sale is reported, so the API's stock always matches
reality. That is exactly the situation the M11 estimator does not face.

Here, a configurable share of sales are deliberately **never recorded**.
The shopkeeper serves the customer and does not write it down. So:

- the API's stock level drifts steadily *above* what is really there
- nothing is missing from the ledger — the ledger is just incomplete,
  which is why no amount of checking it against itself finds the gap
- the simulator holds the true level locally, because it is the only
  party that knows it

That last point is a deliberate departure from the rule in `runner.py`
that the simulator reads stock back from the API rather than tallying
locally. That rule exists so a disagreement with the backend gets
noticed. Here the disagreement is the entire point of the exercise, so
the simulator must keep its own truth or there would be nothing to score
against.

Periodically the shopkeeper counts a shelf properly. That becomes a
`stock_check` carrying the true number — the one honest observation in
the run, and the thing an estimate can be anchored to and scored
against.

This is a separate module rather than a flag threaded through
`runner.py`: the vending loop is proven and validated (M5 through M7),
and the two behave differently enough that interleaving them would
put the working one at risk.
"""

import datetime
import random
import uuid
from dataclasses import dataclass, field

from simulator.client import SmartStockClient
from simulator.config import SimulationConfig
from simulator.devices import demand_multiplier, poisson

SIMULATOR_PASSWORD = "simulated-hardware-1"

# What a kirana shop actually sells loose, and roughly how much of it
# leaves per customer.
BULK_PRODUCTS = (
    ("RICE-LOOSE", "Sona Masoori rice", 0.9),
    ("DAL-TOOR", "Toor dal", 0.45),
    ("SUGAR-LOOSE", "Sugar", 0.6),
)

# The shop is shut overnight. Demand outside these hours is zero, which
# is what gives the estimator's trading-hour logic something real to
# handle.
OPEN_HOUR = 7
CLOSE_HOUR = 21


@dataclass
class Shelf:
    """One product on one shelf, and what is *really* on it."""

    sku: str
    name: str
    kg_per_customer: float
    product_id: str = ""
    position_id: str = ""
    true_units: float = 0.0
    recorded_sales: int = 0
    unrecorded_sales: int = 0
    unrecorded_units: float = 0.0


@dataclass
class KiranaStats:
    ticks: int = 0
    customers: int = 0
    sold_units: float = 0.0
    recorded_units: float = 0.0
    unrecorded_units: float = 0.0
    counts_taken: int = 0
    shelves: list[Shelf] = field(default_factory=list)

    @property
    def unrecorded_share(self) -> float:
        if self.sold_units == 0:
            return 0.0
        return self.unrecorded_units / self.sold_units


def seed_shop(
    client: SmartStockClient, config: SimulationConfig
) -> tuple[str, str, list[Shelf]]:
    """Create the tenant, the shop, its counter and its loose goods."""
    email = f"kirana-{uuid.uuid4().hex[:10]}@example.com"
    client.signup(
        tenant_name=f"Simulated Kirana {datetime.date.today().isoformat()}",
        email=email,
        password=SIMULATOR_PASSWORD,
        business_type="kirana_store",
    )

    site_id = client.create_site("Simulated Kirana Shop")
    machine_id = client.create_machine(
        site_id, "store_section", "Loose goods rack", tracking_mode="manual"
    )

    shelves: list[Shelf] = []
    for sku, name, kg in BULK_PRODUCTS:
        shelf = Shelf(sku=sku, name=name, kg_per_customer=kg)
        shelf.product_id = client.create_product(
            sku, name, unit="kg", sold_loose=True
        )
        shelf.position_id = client.create_position(machine_id, f"RACK-{sku}")
        shelves.append(shelf)

    return email, machine_id, shelves


def _restock(
    client: SmartStockClient,
    machine_id: str,
    shelf: Shelf,
    kg: float,
    moment: datetime.datetime,
) -> None:
    """A sack arrives. Restocks are always recorded — a delivery has a
    bill attached, so it is the sales that go unwritten, not the goods
    coming in."""
    client.post_transaction(
        machine_id=machine_id,
        storage_position_id=shelf.position_id,
        product_id=shelf.product_id,
        transaction_type="restock",
        quantity=round(kg, 3),
        occurred_at=moment,
    )
    shelf.true_units += kg


def run_kirana(
    client: SmartStockClient,
    machine_id: str,
    shelves: list[Shelf],
    config: SimulationConfig,
    *,
    unrecorded_fraction: float,
    count_every_ticks: int,
    on_tick=None,
) -> KiranaStats:
    """Play the shop, recording only some of what it sells."""
    stats = KiranaStats(shelves=shelves)
    rng = random.Random(config.seed ^ 0x4B49)

    start = config.resolved_start()
    for shelf in shelves:
        _restock(client, machine_id, shelf, config.restock_target, start)

    for tick in range(config.ticks):
        moment = config.moment_of(tick)
        open_now = OPEN_HOUR <= moment.hour < CLOSE_HOUR

        for shelf in shelves:
            if open_now:
                _serve(
                    client, machine_id, shelf, moment, config, rng,
                    unrecorded_fraction, stats,
                )
            if shelf.true_units <= config.restock_threshold:
                _restock(client, machine_id, shelf, config.restock_target, moment)

        if count_every_ticks and tick and tick % count_every_ticks == 0:
            _count_everything(client, machine_id, shelves, moment, stats)

        stats.ticks += 1
        if on_tick is not None:
            on_tick(tick, moment, stats)

    # A final count so there is a ground truth to score the estimates
    # against. Without it the run ends with nobody knowing the answer.
    _count_everything(client, machine_id, shelves, config.moment_of(config.ticks), stats)
    return stats


def _serve(
    client: SmartStockClient,
    machine_id: str,
    shelf: Shelf,
    moment: datetime.datetime,
    config: SimulationConfig,
    rng: random.Random,
    unrecorded_fraction: float,
    stats: KiranaStats,
) -> None:
    """Serve this tick's customers, writing only some of them down."""
    # Same hour-of-day and day-of-week shape the vending fleet uses, so
    # the seasonal estimator has a real daily pattern to learn rather
    # than flat noise.
    shape = demand_multiplier(moment)
    customers = poisson(rng, shape * config.tick_hours * 3.0)

    for _ in range(customers):
        wanted = shelf.kg_per_customer * rng.uniform(0.5, 1.5)
        served = min(wanted, shelf.true_units)
        if served <= 0:
            break

        shelf.true_units -= served
        stats.customers += 1
        stats.sold_units += served

        if rng.random() < unrecorded_fraction:
            # Served and not written down. This is the whole point: no
            # row appears anywhere, so the ledger cannot know.
            shelf.unrecorded_sales += 1
            shelf.unrecorded_units += served
            stats.unrecorded_units += served
            continue

        shelf.recorded_sales += 1
        stats.recorded_units += served
        client.post_transaction(
            machine_id=machine_id,
            storage_position_id=shelf.position_id,
            product_id=shelf.product_id,
            transaction_type="sale",
            quantity=-round(served, 3),
            occurred_at=moment,
        )


def _count_everything(
    client: SmartStockClient,
    machine_id: str,
    shelves: list[Shelf],
    moment: datetime.datetime,
    stats: KiranaStats,
) -> None:
    """The shopkeeper walks the shop with a scale.

    The count carries the *true* number. A check never changes stock, so
    the ledger stays as wrong as it was — which is correct: knowing the
    shelf holds 8 kg does not by itself explain where the other 4 went.
    """
    for shelf in shelves:
        client.post_stock_check(
            machine_id=machine_id,
            storage_position_id=shelf.position_id,
            product_id=shelf.product_id,
            counted_units=max(0.0, shelf.true_units),
            checked_at=moment,
        )
    stats.counts_taken += 1
