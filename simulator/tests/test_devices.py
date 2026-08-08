"""Tests for the simulated device logic.

No HTTP and no database — these exercise the pure behaviour, which is
what makes them fast enough to assert exact numbers.
"""

import datetime
import random

from simulator.config import SimulationConfig
from simulator.devices import (
    PROFILES,
    SMART_SHELF,
    VENDING_MACHINE,
    WAREHOUSE,
    SimulatedMachine,
    build_fleet,
    demand_multiplier,
    poisson,
)


def moment(hour: int, weekday_offset: int = 0) -> datetime.datetime:
    """A Monday at `hour`, optionally shifted by whole days."""
    base = datetime.datetime(2026, 8, 3, hour, tzinfo=datetime.timezone.utc)
    return base + datetime.timedelta(days=weekday_offset)


def machine(profile=VENDING_MACHINE, seed=1, wear_per_tick=0.0):
    return SimulatedMachine(
        name="TEST",
        profile=profile,
        demand_rng=random.Random(seed),
        sensor_rng=random.Random(seed + 5000),
        wear_per_tick=wear_per_tick,
    )


# --- demand shape -------------------------------------------------------


def test_lunchtime_is_busier_than_the_small_hours():
    assert demand_multiplier(moment(12)) > demand_multiplier(moment(3))


def test_weekends_are_quieter_than_weekdays():
    friday = demand_multiplier(moment(12, weekday_offset=4))
    saturday = demand_multiplier(moment(12, weekday_offset=5))

    assert saturday < friday


def test_the_hourly_curve_averages_to_one():
    """Normalised, so a profile's mean_sales_per_hour stays meaningful."""
    average = sum(demand_multiplier(moment(hour)) for hour in range(24)) / 24

    # The weekday multiplier for Monday is 1.10, so that is the target.
    assert abs(average - 1.10) < 1e-9


# --- poisson ------------------------------------------------------------


def test_poisson_of_zero_mean_is_always_zero():
    rng = random.Random(0)
    assert [poisson(rng, 0) for _ in range(20)] == [0] * 20


def test_poisson_mean_is_roughly_the_requested_mean():
    rng = random.Random(7)
    draws = [poisson(rng, 3.0) for _ in range(4000)]

    assert abs(sum(draws) / len(draws) - 3.0) < 0.2


def test_poisson_is_not_constant():
    rng = random.Random(7)
    assert len({poisson(rng, 3.0) for _ in range(50)}) > 1


# --- sensors ------------------------------------------------------------


def test_a_healthy_vending_machine_stays_cold():
    healthy = machine(wear_per_tick=0.0)

    for _ in range(200):
        healthy.advance_wear()
    temperatures = [
        reading.value
        for _ in range(50)
        for reading in healthy.read_sensors(moment(12))
        if reading.sensor_type == "temperature_c"
    ]

    assert max(temperatures) < 6.0


def test_a_failing_vending_machine_warms_up_over_time():
    """The signal M7 has to be able to learn."""
    failing = machine(wear_per_tick=0.01)

    def temperature() -> float:
        return next(
            r.value
            for r in failing.read_sensors(moment(12))
            if r.sensor_type == "temperature_c"
        )

    start = temperature()
    for _ in range(100):
        failing.advance_wear()
    end = temperature()

    assert failing.wear == 1.0
    assert end - start > 6.0


def test_wear_never_exceeds_one():
    failing = machine(wear_per_tick=0.5)

    for _ in range(20):
        failing.advance_wear()

    assert failing.wear == 1.0


def test_a_failing_machine_vibrates_more():
    failing = machine(wear_per_tick=1.0)
    failing.advance_wear()

    vibration = next(
        r.value
        for r in failing.read_sensors(moment(12))
        if r.sensor_type == "compressor_vibration"
    )

    assert vibration > 1.0


def test_temperature_is_clamped_to_its_sensor_range():
    absurd = machine(wear_per_tick=1.0)
    absurd.advance_wear()

    temperature = next(
        r.value
        for r in absurd.read_sensors(moment(12))
        if r.sensor_type == "temperature_c"
    )

    assert -2.0 <= temperature <= 30.0


def test_door_open_time_tracks_sales():
    vending = machine()

    quiet = next(
        r.value for r in vending.read_sensors(moment(3), sales=0)
        if r.sensor_type == "door_open_seconds"
    )
    busy = next(
        r.value for r in vending.read_sensors(moment(12), sales=5)
        if r.sensor_type == "door_open_seconds"
    )

    assert quiet == 0.0
    assert busy > 20.0


def test_a_shelf_weighs_what_is_on_it():
    shelf = machine(profile=SMART_SHELF)

    empty = next(
        r.value for r in shelf.read_sensors(moment(12), stock_units=0)
        if r.sensor_type == "weight_kg"
    )
    loaded = next(
        r.value for r in shelf.read_sensors(moment(12), stock_units=30)
        if r.sensor_type == "weight_kg"
    )

    assert empty < 0.1
    assert abs(loaded - 30 * SMART_SHELF.unit_weight_kg) < 0.2


def test_a_shelf_reports_no_weight_when_stock_is_unknown():
    shelf = machine(profile=SMART_SHELF)

    types = {r.sensor_type for r in shelf.read_sensors(moment(12))}

    assert "weight_kg" not in types


def test_a_warehouse_makes_no_sales():
    warehouse = machine(profile=WAREHOUSE)

    assert warehouse.demand(moment(12), tick_hours=1.0) == 0


def test_a_warehouse_reports_temperature_and_humidity():
    warehouse = machine(profile=WAREHOUSE)

    types = {r.sensor_type for r in warehouse.read_sensors(moment(12))}

    assert types == {"temperature_c", "humidity_pct"}


def test_every_profile_is_registered_under_its_own_type():
    assert set(PROFILES) == {"vending_machine", "smart_shelf", "warehouse"}
    assert all(key == profile.machine_type for key, profile in PROFILES.items())


# --- determinism --------------------------------------------------------


def test_the_same_seed_reproduces_the_same_readings():
    """The property the whole simulator's usefulness rests on."""

    def run() -> list[float]:
        fleet = build_fleet(SimulationConfig(seed=42, ticks=10))
        values = []
        for tick in range(10):
            for device in fleet:
                device.advance_wear()
                sales = device.demand(moment(12), 0.25)
                values.append(float(sales))
                values.extend(
                    r.value
                    for r in device.read_sensors(moment(12), sales=sales, stock_units=20)
                )
        return values

    assert run() == run()


def test_a_different_seed_produces_a_different_run():
    def run(seed: int) -> list[int]:
        fleet = build_fleet(SimulationConfig(seed=seed, ticks=10))
        return [d.demand(moment(12), 0.25) for _ in range(10) for d in fleet]

    assert run(1) != run(2)


def test_demand_is_unaffected_by_how_many_sensor_readings_were_taken():
    """Demand must be exogenous, not perturbed by stock outcomes.

    Sensor draws depend on sales, so a shared generator would let a
    stockout shift every later demand figure — and M6 would be
    forecasting a signal its own stock levels had disturbed.
    """
    undisturbed = machine()
    disturbed = machine()

    demands_a = [undisturbed.demand(moment(12), 0.25) for _ in range(20)]

    demands_b = []
    for _ in range(20):
        # Interleave sensor reads, including the sales-dependent ones.
        disturbed.read_sensors(moment(12), sales=7, stock_units=15)
        disturbed.read_sensors(moment(12), sales=0)
        demands_b.append(disturbed.demand(moment(12), 0.25))

    assert demands_a == demands_b


def test_door_sensor_draw_count_does_not_depend_on_sales():
    """Otherwise a busy tick would shift the sensor stream for later ones."""
    quiet = machine()
    busy = machine()

    quiet.read_sensors(moment(3), sales=0)
    busy.read_sensors(moment(3), sales=9)

    # Same number of draws consumed, so the streams stay aligned.
    after_quiet = next(
        r.value for r in quiet.read_sensors(moment(12))
        if r.sensor_type == "temperature_c"
    )
    after_busy = next(
        r.value for r in busy.read_sensors(moment(12))
        if r.sensor_type == "temperature_c"
    )
    assert after_quiet == after_busy


def test_adding_a_machine_does_not_change_the_existing_ones():
    """Per-machine generators, so the fleet size is not a hidden input."""
    three = build_fleet(SimulationConfig(seed=5, vending_machines=3))
    four = build_fleet(SimulationConfig(seed=5, vending_machines=4))

    first_three = [d.demand(moment(12), 0.25) for d in three[:3]]
    same_three = [d.demand(moment(12), 0.25) for d in four[:3]]

    assert first_three == same_three


# --- fleet construction -------------------------------------------------


def test_the_simulated_clock_does_not_move_while_you_read_it():
    """A clock that answers differently each call is not a clock."""
    config = SimulationConfig(ticks=10)

    first = [config.moment_of(tick) for tick in range(10)]
    second = [config.moment_of(tick) for tick in range(10)]

    assert first == second
    assert config.resolved_start() == config.resolved_start()


def test_an_explicit_start_is_respected():
    fixed = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    config = SimulationConfig(start_at=fixed, ticks=4, tick_minutes=60)

    assert config.resolved_start() == fixed
    assert config.moment_of(3) == fixed + datetime.timedelta(hours=3)


def test_two_configs_for_the_same_run_compare_equal():
    """The resolved clock is derived state, not part of the run's identity."""
    assert SimulationConfig(seed=5) == SimulationConfig(seed=5)


def test_the_fleet_matches_the_requested_counts():
    fleet = build_fleet(
        SimulationConfig(vending_machines=3, smart_shelves=2, warehouses=1)
    )

    types = [d.profile.machine_type for d in fleet]
    assert types.count("vending_machine") == 3
    assert types.count("smart_shelf") == 2
    assert types.count("warehouse") == 1


def test_machine_names_are_unique_and_readable():
    fleet = build_fleet(SimulationConfig(vending_machines=2, smart_shelves=1, warehouses=1))

    names = [d.name for d in fleet]
    assert names == ["VM-01", "VM-02", "SHELF-01", "WH-01"]
    assert len(set(names)) == len(names)


def test_the_requested_fraction_of_machines_is_failing():
    fleet = build_fleet(
        SimulationConfig(vending_machines=8, smart_shelves=0, warehouses=0,
                         failing_fraction=0.25)
    )

    assert sum(1 for d in fleet if d.is_failing) == 2


def test_no_machine_fails_when_the_fraction_is_zero():
    fleet = build_fleet(SimulationConfig(failing_fraction=0.0))

    assert not any(d.is_failing for d in fleet)


def test_the_same_seed_breaks_the_same_machines():
    first = build_fleet(SimulationConfig(seed=99, vending_machines=8))
    second = build_fleet(SimulationConfig(seed=99, vending_machines=8))

    assert [d.is_failing for d in first] == [d.is_failing for d in second]


def test_a_failing_machine_reaches_full_wear_by_the_end_of_the_run():
    config = SimulationConfig(seed=99, ticks=50, vending_machines=4)
    fleet = build_fleet(config)
    failing = next(d for d in fleet if d.is_failing)

    for _ in range(config.ticks):
        failing.advance_wear()

    assert failing.wear == 1.0
