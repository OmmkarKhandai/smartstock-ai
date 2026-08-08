"""The simulation loop.

Each tick advances the simulated clock, asks every machine what happened,
and reports it through the API:

1. wear creeps up, so failing machines drift further out of band
2. demand is drawn for the tick
3. as much of that demand as stock allows becomes `sale` transactions
4. a machine at or below its threshold is restocked from the warehouse
5. sensor readings for every machine go out in one batch

**Stock comes from the API, not from a local tally.** The simulator could
track what it dispensed, but then a disagreement with the backend would
go unnoticed — which is exactly the kind of bug worth catching. Reading
levels back each tick costs a request per machine and makes the API the
single source of truth.

**Sales are split across batches, earliest expiry first.** A transaction
must name its batch, so the runner picks in the same FEFO order the
movement endpoint uses. Selling the newest stock while older cans expire
would be the wrong behaviour to simulate.
"""

import datetime
from dataclasses import dataclass, field

from simulator.client import SmartStockClient, iso
from simulator.config import SimulationConfig
from simulator.devices import SimulatedMachine
from simulator.scenario import ProductPlan, SeededWorld


@dataclass
class RunStats:
    """What a run produced, for the summary line and for tests."""

    ticks: int = 0
    demanded: int = 0
    sold: int = 0
    lost_to_stockout: int = 0
    restocks: int = 0
    warehouse_replenishments: int = 0
    readings: int = 0
    failing_machines: list[str] = field(default_factory=list)

    @property
    def service_level(self) -> float:
        """Share of demand actually met. 1.0 means nothing was lost."""
        if self.demanded == 0:
            return 1.0
        return self.sold / self.demanded


def run_simulation(
    client: SmartStockClient,
    world: SeededWorld,
    config: SimulationConfig,
    *,
    on_tick=None,
) -> RunStats:
    """Play the whole simulation, returning what happened."""
    stats = RunStats(
        failing_machines=[m.name for m in world.fleet if m.is_failing]
    )

    for tick in range(config.ticks):
        moment = config.moment_of(tick)
        readings: list[dict] = []

        for device in world.fleet:
            device.advance_wear()
            sales = 0
            stock_units: int | None = None

            if device.product_sku is not None:
                plan = world.products[device.product_sku]
                sales, stock_units = _serve_demand(
                    client, world, device, plan, moment, config, stats
                )


            readings.extend(
                {
                    "machine_id": device.machine_id,
                    "sensor_type": reading.sensor_type,
                    "value": reading.value,
                    "recorded_at": iso(reading.recorded_at),
                }
                for reading in device.read_sensors(
                    moment, sales=sales, stock_units=stock_units
                )
            )

        stats.readings += client.post_sensor_readings(readings)
        stats.ticks += 1
        if on_tick is not None:
            on_tick(tick, moment, stats)

    return stats


def _serve_demand(
    client: SmartStockClient,
    world: SeededWorld,
    device: SimulatedMachine,
    plan: ProductPlan,
    moment: datetime.datetime,
    config: SimulationConfig,
    stats: RunStats,
) -> tuple[int, int]:
    """Sell what stock allows, then restock if the machine is low.

    Returns the units sold and the stock left, which the sensors need.
    """
    demand = device.demand(moment, config.tick_hours)
    stats.demanded += demand

    rows = _stock_rows(client, device, plan)
    available = sum(rows.values())

    sold = min(demand, available)
    if sold:
        _record_sales(client, device, plan, rows, sold, moment)
        stats.sold += sold
    if demand > sold:
        # Demand that arrived with nothing to sell. Recorded through the
        # API, not just counted locally: the transaction log cannot show
        # it, so without this row the history says nobody wanted
        # anything — and a forecast fitted on that under-predicts exactly
        # the machines that keep running dry.
        stats.lost_to_stockout += demand - sold
        client.post_unmet_demand(
            machine_id=device.machine_id or "",
            product_id=plan.product_id,
            units=demand - sold,
            storage_position_id=device.position_id,
            occurred_at=moment,
        )

    remaining = available - sold
    if remaining <= config.restock_threshold:
        moved = _restock(client, world, device, plan, config, stats, moment)
        remaining += moved

    return sold, remaining


def _stock_rows(
    client: SmartStockClient, device: SimulatedMachine, plan: ProductPlan
) -> dict[str | None, int]:
    """Units per batch at this machine's position."""
    rows = client.stock_levels(storage_position_id=device.position_id)
    return {
        row["batch_id"]: row["quantity"]
        for row in rows
        if row["product_id"] == plan.product_id and row["quantity"] > 0
    }


def _record_sales(
    client: SmartStockClient,
    device: SimulatedMachine,
    plan: ProductPlan,
    rows: dict[str | None, int],
    total: int,
    moment: datetime.datetime,
) -> None:
    """Post sale transactions, draining batches earliest-expiry first."""
    remaining = total
    # plan.batch_ids is already earliest-first; anything not in that list
    # (batchless stock) goes last, matching the engine's FEFO ordering.
    ordered = [b for b in plan.batch_ids if b in rows]
    ordered += [b for b in rows if b not in plan.batch_ids]

    for batch_id in ordered:
        if remaining <= 0:
            break
        take = min(rows[batch_id], remaining)
        client.post_transaction(
            machine_id=device.machine_id or "",
            storage_position_id=device.position_id or "",
            product_id=plan.product_id,
            transaction_type="sale",
            quantity=-take,  # signed delta: a sale is negative
            batch_id=batch_id,
            occurred_at=moment,  # simulated time, not wall clock
        )
        remaining -= take


def _restock(
    client: SmartStockClient,
    world: SeededWorld,
    device: SimulatedMachine,
    plan: ProductPlan,
    config: SimulationConfig,
    stats: RunStats,
    moment: datetime.datetime,
) -> int:
    """Refill a machine from the warehouse, topping the warehouse up first.

    The move is a stock movement rather than a restock transaction, so
    goods come out of the warehouse instead of appearing from nowhere —
    and the engine picks the batches first-expiry-first-out.
    """
    warehouse = world.warehouse
    if warehouse is None:
        return 0

    wanted = config.restock_target - config.restock_threshold
    if wanted <= 0:
        return 0

    in_warehouse = client.stock_for_product(
        warehouse.position_id or "", plan.product_id
    )
    if in_warehouse < wanted:
        # A delivery arrives. Without this the fleet would quietly starve
        # partway through a long run and the data would go flat.
        client.post_transaction(
            machine_id=warehouse.machine_id or "",
            storage_position_id=warehouse.position_id or "",
            product_id=plan.product_id,
            transaction_type="restock",
            quantity=config.warehouse_opening_stock,
            batch_id=plan.batch_ids[-1],
            occurred_at=moment,
        )
        stats.warehouse_replenishments += 1

    response = client.post_movement(
        from_position_id=warehouse.position_id or "",
        to_position_id=device.position_id or "",
        product_id=plan.product_id,
        quantity=wanted,
        occurred_at=moment,
    )
    if not response.is_success:
        return 0

    stats.restocks += 1
    return wanted
