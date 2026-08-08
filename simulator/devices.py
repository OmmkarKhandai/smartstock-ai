"""What a simulated machine does in one tick.

Pure logic: given a moment and a random generator, a machine says how
many units were demanded and what its sensors read. Nothing here knows
about HTTP, stock levels or the database — the runner turns these
answers into API calls.

Two deliberate properties, both there so later milestones have real
signal to work with rather than noise:

**Demand has shape.** Sales follow an hour-of-day curve and a
day-of-week multiplier, so M6's forecasting has genuine seasonality to
find. Flat random demand would make any forecast look equally good.

**Some machines degrade.** A machine carries a hidden `wear` that
climbs each tick; sensors drift away from their baseline in proportion.
A failing fridge warms up and vibrates more, which is exactly the
pattern M7's failure prediction needs to be able to learn.
"""

import datetime
import math
import random
from dataclasses import dataclass, field

# Relative demand by hour of day, modelled on an office site: quiet
# overnight, a morning ramp, a lunch peak and an afternoon bump.
# Normalised to a mean of 1.0 so the daily average still matches a
# profile's mean_sales_per_hour.
_HOURLY_SHAPE = (
    0.20, 0.15, 0.10, 0.10, 0.15, 0.30,
    0.60, 1.20, 1.60, 1.30, 1.10, 1.50,
    2.20, 2.00, 1.20, 1.40, 1.60, 1.30,
    0.90, 0.70, 0.60, 0.50, 0.40, 0.30,
)
_HOURLY_MEAN = sum(_HOURLY_SHAPE) / len(_HOURLY_SHAPE)

# Monday..Sunday. Deliberately NOT normalised: weekends really are
# quieter, and flattening that away would erase a pattern worth learning.
_WEEKDAY_SHAPE = (1.10, 1.05, 1.05, 1.10, 1.20, 0.50, 0.35)


def demand_multiplier(moment: datetime.datetime) -> float:
    """How busy this moment is, relative to an average hour."""
    hourly = _HOURLY_SHAPE[moment.hour] / _HOURLY_MEAN
    return hourly * _WEEKDAY_SHAPE[moment.weekday()]


def poisson(rng: random.Random, mean: float) -> int:
    """Draw a count from a Poisson distribution (Knuth's method).

    Counts of independent arrivals — vending sales in a quarter hour —
    are Poisson, not uniform. `random` has no Poisson, and the means
    here are small, so the textbook algorithm is fine. It underflows for
    large means, hence the cap.
    """
    if mean <= 0:
        return 0
    mean = min(mean, 20.0)
    limit = math.exp(-mean)
    count, product = 0, rng.random()
    while product > limit:
        count += 1
        product *= rng.random()
    return count


@dataclass(frozen=True)
class SensorSpec:
    """One sensor's normal behaviour and how failure shows up in it."""

    name: str
    baseline: float
    noise: float
    # Added to the baseline at wear == 1.0. A failing fridge compressor
    # lets the cabinet warm, so temperature has a large positive drift.
    drift_at_full_wear: float = 0.0
    minimum: float | None = None
    maximum: float | None = None
    decimals: int = 2

    def read(self, rng: random.Random, wear: float) -> float:
        value = (
            self.baseline
            + self.drift_at_full_wear * wear
            + rng.gauss(0.0, self.noise)
        )
        if self.minimum is not None:
            value = max(self.minimum, value)
        if self.maximum is not None:
            value = min(self.maximum, value)
        return round(value, self.decimals)


@dataclass(frozen=True)
class MachineProfile:
    """How one type of machine behaves."""

    machine_type: str
    sensors: tuple[SensorSpec, ...]
    mean_sales_per_hour: float = 0.0
    # Smart shelves weigh their contents, so the reading follows stock.
    unit_weight_kg: float | None = None
    # Each vending sale opens the door for roughly this long.
    seconds_per_door_open: float = 0.0


VENDING_MACHINE = MachineProfile(
    machine_type="vending_machine",
    mean_sales_per_hour=3.0,
    seconds_per_door_open=6.0,
    sensors=(
        # A healthy chiller holds ~4C; a failing one climbs past 12C.
        SensorSpec("temperature_c", baseline=4.0, noise=0.35,
                   drift_at_full_wear=9.0, minimum=-2.0, maximum=30.0),
        SensorSpec("compressor_vibration", baseline=0.35, noise=0.04,
                   drift_at_full_wear=1.30, minimum=0.0, decimals=3),
    ),
)

SMART_SHELF = MachineProfile(
    machine_type="smart_shelf",
    mean_sales_per_hour=1.6,
    unit_weight_kg=0.33,
    sensors=(
        SensorSpec("temperature_c", baseline=20.0, noise=0.5,
                   drift_at_full_wear=3.0),
    ),
)

WAREHOUSE = MachineProfile(
    machine_type="warehouse",
    # A warehouse position is a source for restocking, not a sales point.
    mean_sales_per_hour=0.0,
    sensors=(
        SensorSpec("temperature_c", baseline=18.0, noise=0.7,
                   drift_at_full_wear=6.0),
        SensorSpec("humidity_pct", baseline=45.0, noise=2.5,
                   drift_at_full_wear=22.0, minimum=0.0, maximum=100.0),
    ),
)

PROFILES: dict[str, MachineProfile] = {
    profile.machine_type: profile
    for profile in (VENDING_MACHINE, SMART_SHELF, WAREHOUSE)
}


@dataclass(frozen=True)
class Reading:
    sensor_type: str
    value: float
    recorded_at: datetime.datetime


@dataclass
class SimulatedMachine:
    """A machine's live simulation state.

    Each machine owns generators seeded from the run seed and its own
    index, so one machine's draws are independent of how many others
    exist — adding a fourth vending machine does not change what the
    first three do.

    **Demand and sensors draw from separate generators.** Sharing one
    would make demand depend on how many sensor draws happened, and a
    sensor draw depends on sales — so a stockout would silently shift
    every later demand figure. Demand has to be exogenous, or M6 would
    be forecasting a signal that its own stock outcomes had perturbed.
    """

    name: str
    profile: MachineProfile
    demand_rng: random.Random
    sensor_rng: random.Random
    wear_per_tick: float = 0.0
    wear: float = 0.0
    # Filled in by the scenario once the API has created the real rows.
    machine_id: str | None = None
    position_id: str | None = None
    # Which product this machine sells. None for a warehouse, which is a
    # source for restocking rather than a sales point.
    product_sku: str | None = None

    @property
    def is_failing(self) -> bool:
        return self.wear_per_tick > 0.0

    def advance_wear(self) -> None:
        self.wear = min(1.0, self.wear + self.wear_per_tick)

    def demand(self, moment: datetime.datetime, tick_hours: float) -> int:
        """Units customers want this tick, before stock is considered."""
        if self.profile.mean_sales_per_hour <= 0:
            return 0
        expected = (
            self.profile.mean_sales_per_hour
            * tick_hours
            * demand_multiplier(moment)
        )
        return poisson(self.demand_rng, expected)

    def read_sensors(
        self,
        moment: datetime.datetime,
        *,
        sales: int = 0,
        stock_units: int | None = None,
    ) -> list[Reading]:
        """This tick's sensor readings.

        `sales` and `stock_units` let the two sensors that should track
        activity actually track it — a door that opens per sale, and a
        shelf that weighs what is on it. Without them those readings
        would be noise pretending to be telemetry.
        """
        readings = [
            Reading(spec.name, spec.read(self.sensor_rng, self.wear), moment)
            for spec in self.profile.sensors
        ]

        if self.profile.seconds_per_door_open:
            # Drawn unconditionally, then discarded when nothing sold, so
            # the number of draws per tick stays fixed. A conditional draw
            # would make the sensor stream depend on sales volume.
            jitter = self.sensor_rng.gauss(0.0, 0.8)
            open_seconds = sales * self.profile.seconds_per_door_open
            readings.append(
                Reading(
                    "door_open_seconds",
                    max(0.0, round(open_seconds + (jitter if sales else 0.0), 2)),
                    moment,
                )
            )

        if self.profile.unit_weight_kg is not None and stock_units is not None:
            readings.append(
                Reading(
                    "weight_kg",
                    max(0.0, round(
                        stock_units * self.profile.unit_weight_kg
                        + self.sensor_rng.gauss(0.0, 0.02),
                        3,
                    )),
                    moment,
                )
            )

        return readings


def build_fleet(config) -> list[SimulatedMachine]:
    """Create the simulated fleet described by `config`.

    Which machines fail is chosen from the run seed, so a given seed
    always breaks the same ones.
    """
    wanted: list[tuple[str, MachineProfile]] = []
    for index in range(config.vending_machines):
        wanted.append((f"VM-{index + 1:02d}", VENDING_MACHINE))
    for index in range(config.smart_shelves):
        wanted.append((f"SHELF-{index + 1:02d}", SMART_SHELF))
    for index in range(config.warehouses):
        wanted.append((f"WH-{index + 1:02d}", WAREHOUSE))

    chooser = random.Random(config.seed)
    failing_count = round(len(wanted) * config.failing_fraction)
    failing = set(chooser.sample(range(len(wanted)), failing_count))

    fleet = []
    for index, (name, profile) in enumerate(wanted):
        # Derived seeds: independent per machine and per concern, still
        # fixed by the run seed. The two multipliers just keep the demand
        # and sensor streams from colliding.
        demand_rng = random.Random(config.seed * 1_000_003 + index)
        sensor_rng = random.Random(config.seed * 7_368_787 + index)
        if index in failing:
            # Reaches full wear near the end of the run, so the history
            # contains the whole slide from healthy to failed.
            wear_per_tick = 1.0 / max(1, config.ticks)
        else:
            wear_per_tick = 0.0
        fleet.append(
            SimulatedMachine(
                name=name,
                profile=profile,
                demand_rng=demand_rng,
                sensor_rng=sensor_rng,
                wear_per_tick=wear_per_tick,
            )
        )
    return fleet
