"""Tests for the simulation loop.

The runner is exercised against a fake client that keeps stock in a dict
and mimics the engine's rules — signed deltas, no negative stock, FEFO
movements. That keeps these tests fast and independent of a running
server; the real API is covered by the backend's own suite and by the
end-to-end run.
"""

import datetime
import random

import pytest

from simulator.__main__ import build_parser, config_from_args
from simulator.config import SimulationConfig
from simulator.devices import SMART_SHELF, VENDING_MACHINE, WAREHOUSE, SimulatedMachine
from simulator.runner import RunStats, run_simulation
from simulator.scenario import ProductPlan, SeededWorld


class FakeResponse:
    def __init__(self, ok: bool = True) -> None:
        self._ok = ok

    @property
    def is_success(self) -> bool:
        return self._ok


class FakeClient:
    """In-memory stand-in for SmartStockClient.

    Batch ordering follows insertion order, which the scenario fills
    oldest-expiry-first — the same order the real FEFO query produces.
    """

    def __init__(self) -> None:
        self.stock: dict[tuple[str, str, str | None], int] = {}
        self.transactions: list[tuple[str, int, str | None]] = []
        self.movements: list[tuple[str, str, int]] = []
        self.reading_batches: list[int] = []
        self.occurred_at_seen: list[object] = []
        self.unmet: list[tuple] = []

    # --- reads ---

    def stock_levels(self, machine_id=None, storage_position_id=None):
        return [
            {
                "storage_position_id": position,
                "product_id": product,
                "batch_id": batch,
                "quantity": quantity,
            }
            for (position, product, batch), quantity in self.stock.items()
            if quantity > 0
            and (storage_position_id is None or position == storage_position_id)
        ]

    def stock_for_product(self, position: str, product: str) -> int:
        return sum(
            quantity
            for (pos, prod, _batch), quantity in self.stock.items()
            if pos == position and prod == product
        )

    # --- writes ---

    def post_transaction(
        self,
        *,
        machine_id,
        storage_position_id,
        product_id,
        transaction_type,
        quantity,
        batch_id=None,
        occurred_at=None,
    ):
        self.occurred_at_seen.append(occurred_at)
        key = (storage_position_id, product_id, batch_id)
        new_level = self.stock.get(key, 0) + quantity
        if new_level < 0:
            return FakeResponse(False)  # the engine's 409
        self.stock[key] = new_level
        self.transactions.append((transaction_type, quantity, batch_id))
        return FakeResponse(True)

    def post_unmet_demand(
        self, *, machine_id, product_id, units, storage_position_id=None, occurred_at=None
    ):
        self.unmet.append((machine_id, product_id, units, occurred_at))
        return FakeResponse(True)

    def post_movement(
        self, *, from_position_id, to_position_id, product_id, quantity, occurred_at=None
    ):
        sources = [
            key
            for key in self.stock
            if key[0] == from_position_id and key[1] == product_id and self.stock[key] > 0
        ]
        if sum(self.stock[key] for key in sources) < quantity:
            return FakeResponse(False)

        remaining = quantity
        for key in sources:
            if remaining <= 0:
                break
            taken = min(self.stock[key], remaining)
            self.stock[key] -= taken
            remaining -= taken
            destination = (to_position_id, product_id, key[2])
            self.stock[destination] = self.stock.get(destination, 0) + taken

        self.movements.append((from_position_id, to_position_id, quantity))
        return FakeResponse(True)

    def post_sensor_readings(self, readings):
        self.reading_batches.append(len(readings))
        return len(readings)


def make_world(
    *,
    vending: int = 1,
    shelves: int = 0,
    warehouse: bool = True,
    warehouse_stock: int = 1000,
    machine_stock: int = 40,
    client: FakeClient | None = None,
    seed: int = 3,
) -> tuple[FakeClient, SeededWorld]:
    """A world wired up by hand, skipping the API entirely."""
    client = client or FakeClient()
    plan = ProductPlan(sku="COLA-330", product_id="prod-1", batch_ids=["old", "new"])

    fleet: list[SimulatedMachine] = []
    for index in range(vending):
        fleet.append(
            SimulatedMachine(
                name=f"VM-{index + 1:02d}",
                profile=VENDING_MACHINE,
                demand_rng=random.Random(seed + index),
                sensor_rng=random.Random(seed + 5000 + index),
                machine_id=f"vm-{index}",
                position_id=f"vm-pos-{index}",
                product_sku="COLA-330",
            )
        )
    for index in range(shelves):
        fleet.append(
            SimulatedMachine(
                name=f"SHELF-{index + 1:02d}",
                profile=SMART_SHELF,
                demand_rng=random.Random(seed + 100 + index),
                sensor_rng=random.Random(seed + 5100 + index),
                machine_id=f"shelf-{index}",
                position_id=f"shelf-pos-{index}",
                product_sku="COLA-330",
            )
        )

    warehouse_device = None
    if warehouse:
        warehouse_device = SimulatedMachine(
            name="WH-01",
            profile=WAREHOUSE,
            demand_rng=random.Random(seed + 999),
            sensor_rng=random.Random(seed + 5999),
            machine_id="wh-0",
            position_id="wh-pos",
        )
        fleet.append(warehouse_device)
        # Old batch first, so insertion order is FEFO order.
        client.stock[("wh-pos", "prod-1", "old")] = warehouse_stock // 4
        client.stock[("wh-pos", "prod-1", "new")] = warehouse_stock - warehouse_stock // 4

    for device in fleet:
        if device.product_sku and machine_stock:
            client.stock[(device.position_id, "prod-1", "new")] = machine_stock

    world = SeededWorld(
        tenant_id="tenant-1",
        email="sim@example.com",
        site_id="site-1",
        products={"COLA-330": plan},
        fleet=fleet,
        warehouse=warehouse_device,
    )
    return client, world


# --- the loop -----------------------------------------------------------


def test_a_run_reports_every_tick():
    fake, world = make_world()
    config = SimulationConfig(ticks=12, vending_machines=1, warehouses=1)

    stats = run_simulation(fake, world, config)

    assert stats.ticks == 12
    assert len(fake.reading_batches) == 12


def test_sensor_readings_are_batched_once_per_tick():
    fake, world = make_world(vending=2)
    config = SimulationConfig(ticks=5)

    run_simulation(fake, world, config)

    # 2 vending machines (2 sensors + door) + 1 warehouse (2 sensors).
    assert all(count == 2 * 3 + 2 for count in fake.reading_batches)


def test_a_shelf_reports_its_weight_because_stock_is_known():
    fake, world = make_world(vending=0, shelves=1)
    config = SimulationConfig(ticks=3)

    run_simulation(fake, world, config)

    # shelf: temperature + weight, warehouse: temperature + humidity.
    assert all(count == 4 for count in fake.reading_batches)


def test_sales_carry_the_simulated_moment_not_the_wall_clock():
    """Otherwise a simulated week lands inside a few seconds of real time."""
    fake, world = make_world()
    config = SimulationConfig(ticks=30, tick_minutes=60)

    run_simulation(fake, world, config)

    stamped = [m for m in fake.occurred_at_seen if m is not None]
    assert stamped, "expected sales to be stamped with simulated time"
    # The stamps must span the simulated run, not one instant.
    assert max(stamped) - min(stamped) > datetime.timedelta(hours=10)
    assert min(stamped) >= config.resolved_start()


def test_sales_are_recorded_as_negative_deltas():
    fake, world = make_world()
    config = SimulationConfig(ticks=40)

    run_simulation(fake, world, config)

    sales = [t for t in fake.transactions if t[0] == "sale"]
    assert sales, "expected some sales over 40 ticks"
    assert all(quantity < 0 for _type, quantity, _batch in sales)


def test_stock_falls_as_units_sell():
    fake, world = make_world(machine_stock=40)
    config = SimulationConfig(ticks=20, restock_threshold=0, restock_target=0)

    stats = run_simulation(fake, world, config)

    assert stats.sold > 0
    assert fake.stock_for_product("vm-pos-0", "prod-1") == 40 - stats.sold


def test_demand_beyond_stock_is_counted_as_lost():
    fake, world = make_world(machine_stock=0, warehouse=False)
    config = SimulationConfig(ticks=40)

    stats = run_simulation(fake, world, config)

    assert stats.demanded > 0
    assert stats.sold == 0
    assert stats.lost_to_stockout == stats.demanded
    assert stats.service_level == 0.0


def test_lost_demand_is_reported_not_just_counted():
    """The transaction log cannot show a stockout — this row is the only
    record that anyone wanted anything, so it has to reach the API."""
    fake, world = make_world(machine_stock=0, warehouse=False)
    config = SimulationConfig(ticks=40)

    stats = run_simulation(fake, world, config)

    assert stats.lost_to_stockout > 0
    assert sum(units for _m, _p, units, _t in fake.unmet) == stats.lost_to_stockout


def test_lost_demand_carries_the_simulated_moment():
    fake, world = make_world(machine_stock=0, warehouse=False)

    run_simulation(fake, world, SimulationConfig(ticks=40, tick_minutes=60))

    stamps = [t for _m, _p, _u, t in fake.unmet if t is not None]
    assert stamps
    assert max(stamps) - min(stamps) > datetime.timedelta(hours=5)


def test_nothing_lost_means_nothing_reported():
    fake, world = make_world(machine_stock=5000, warehouse_stock=50_000)

    stats = run_simulation(fake, world, SimulationConfig(ticks=40))

    assert stats.lost_to_stockout == 0
    assert fake.unmet == []


def test_nothing_is_lost_when_stock_is_plentiful():
    fake, world = make_world(machine_stock=5000, warehouse_stock=50_000)
    config = SimulationConfig(ticks=40)

    stats = run_simulation(fake, world, config)

    assert stats.lost_to_stockout == 0
    assert stats.service_level == 1.0


# --- FEFO ---------------------------------------------------------------


def test_sales_drain_the_oldest_batch_first():
    fake, world = make_world(machine_stock=0, warehouse=False)
    fake.stock[("vm-pos-0", "prod-1", "old")] = 4
    fake.stock[("vm-pos-0", "prod-1", "new")] = 100
    config = SimulationConfig(ticks=60, restock_threshold=0, restock_target=0)

    run_simulation(fake, world, config)

    assert fake.stock[("vm-pos-0", "prod-1", "old")] == 0
    assert fake.stock[("vm-pos-0", "prod-1", "new")] < 100


def test_the_newer_batch_is_untouched_while_the_older_lasts():
    fake, world = make_world(machine_stock=0, warehouse=False)
    fake.stock[("vm-pos-0", "prod-1", "old")] = 10_000
    fake.stock[("vm-pos-0", "prod-1", "new")] = 50
    config = SimulationConfig(ticks=20, restock_threshold=0, restock_target=0)

    run_simulation(fake, world, config)

    assert fake.stock[("vm-pos-0", "prod-1", "new")] == 50


# --- restocking ---------------------------------------------------------


def test_a_low_machine_is_restocked_from_the_warehouse():
    fake, world = make_world(machine_stock=1, warehouse_stock=1000)
    config = SimulationConfig(ticks=6, restock_threshold=6, restock_target=40)

    stats = run_simulation(fake, world, config)

    assert stats.restocks >= 1
    assert fake.movements
    assert fake.stock_for_product("wh-pos", "prod-1") < 1000


def test_restocking_moves_goods_rather_than_inventing_them():
    fake, world = make_world(machine_stock=1, warehouse_stock=1000)
    config = SimulationConfig(ticks=8, restock_threshold=6, restock_target=40)
    before = fake.stock_for_product("wh-pos", "prod-1") + fake.stock_for_product(
        "vm-pos-0", "prod-1"
    )

    stats = run_simulation(fake, world, config)
    after = fake.stock_for_product("wh-pos", "prod-1") + fake.stock_for_product(
        "vm-pos-0", "prod-1"
    )

    # Everything unaccounted for was sold; nothing appeared from nowhere.
    assert before - after == stats.sold
    assert stats.warehouse_replenishments == 0


def test_an_empty_warehouse_takes_a_delivery():
    fake, world = make_world(machine_stock=1, warehouse_stock=4)
    config = SimulationConfig(ticks=6, restock_threshold=6, restock_target=40)

    stats = run_simulation(fake, world, config)

    assert stats.warehouse_replenishments >= 1
    assert stats.restocks >= 1


def test_without_a_warehouse_no_restocking_happens():
    fake, world = make_world(machine_stock=10, warehouse=False)
    config = SimulationConfig(ticks=40, restock_threshold=6, restock_target=40)

    stats = run_simulation(fake, world, config)

    assert stats.restocks == 0
    assert fake.movements == []


# --- stats --------------------------------------------------------------


def test_failing_machines_are_named_in_the_stats():
    fake, world = make_world()
    world.fleet[0].wear_per_tick = 0.05

    stats = run_simulation(fake, world, SimulationConfig(ticks=2))

    assert stats.failing_machines == ["VM-01"]


def test_service_level_of_an_idle_run_is_one():
    assert RunStats().service_level == 1.0


def test_wear_advances_over_the_run():
    fake, world = make_world()
    world.fleet[0].wear_per_tick = 0.1

    run_simulation(fake, world, SimulationConfig(ticks=5))

    assert world.fleet[0].wear == pytest.approx(0.5)


# --- CLI ----------------------------------------------------------------


def test_cli_defaults_match_the_config_defaults():
    args = build_parser().parse_args([])

    assert config_from_args(args) == SimulationConfig()


def test_cli_overrides_are_applied():
    args = build_parser().parse_args(
        ["--seed", "7", "--ticks", "10", "--vending-machines", "5"]
    )
    config = config_from_args(args)

    assert (config.seed, config.ticks, config.vending_machines) == (7, 10, 5)
