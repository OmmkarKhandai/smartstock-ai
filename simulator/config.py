"""Simulation parameters.

Everything adjustable lives here so a run is described by one object,
and two runs with the same config produce byte-identical output.
"""

import datetime
import decimal
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SimulationConfig:
    """One complete description of a simulated run.

    `seed` is what makes runs reproducible. Every random draw in the
    simulator comes from a generator derived from it, so the same seed
    replays the same fleet, the same demand and the same failures.
    """

    seed: int = 20260808

    # Simulated time. The clock is *simulated*, not the wall clock, so a
    # week of history can be generated in a few seconds — which is the
    # whole point of having a simulator rather than waiting a week.
    tick_minutes: int = 15
    ticks: int = 96  # 96 x 15min = one day
    start_at: datetime.datetime | None = None  # defaults to `ticks` ago

    # Fleet size.
    vending_machines: int = 3
    smart_shelves: int = 1
    warehouses: int = 1

    # Inventory behaviour. A machine restocks when it drops to the
    # threshold, which is what produces the sawtooth pattern M6 will
    # later try to forecast.
    restock_threshold: int = 6
    restock_target: int = 40
    warehouse_opening_stock: int = 5000

    # Fraction of machines given a failing component. Their sensors drift
    # out of the normal band over the run, so M7 has something to learn
    # from rather than pure noise.
    failing_fraction: float = 0.25

    # Products the simulated fleet sells.
    product_skus: tuple[str, ...] = field(
        default_factory=lambda: ("COLA-330", "WATER-500", "CRISPS-40")
    )

    # What the fleet charges. Derived per product rather than listed
    # beside the SKUs, so adding a fourth product cannot leave a
    # catalogue half-priced.
    #
    # The fleet sells at a price at all because M12's takings report has
    # nothing to total otherwise: an unpriced catalogue makes every day
    # "incomplete", which is the correct answer and a useless
    # demonstration. Set base_sale_price to None to sell unpriced and
    # exercise that path instead.
    #
    # Halves and quarters, deliberately: these cross the API as JSON
    # numbers, and a price that is an exact binary fraction survives that
    # trip unrounded. The backend keeps the authoritative Decimal.
    base_sale_price: decimal.Decimal | None = decimal.Decimal("45.00")
    sale_price_step: decimal.Decimal = decimal.Decimal("12.50")

    # Resolved once in __post_init__ and never recomputed. Excluded from
    # equality and repr because it is derived state, not a knob: two
    # configs describing the same run should compare equal even though
    # they were built a millisecond apart.
    _start: datetime.datetime | None = field(
        default=None, compare=False, repr=False
    )

    def __post_init__(self) -> None:
        """Pin the simulated clock at construction.

        This used to be computed on every call, which meant the clock
        moved while you read it — `moment_of(5)` returned a slightly
        different answer each time, so a run's timestamps were never
        quite reproducible and sales could land in the wrong bucket. A
        simulated clock has to be fixed, or it is not a clock.
        """
        start = self.start_at
        if start is None:
            span = datetime.timedelta(minutes=self.tick_minutes * self.ticks)
            start = datetime.datetime.now(datetime.timezone.utc) - span
        object.__setattr__(self, "_start", start)

    def resolved_start(self) -> datetime.datetime:
        """The simulated clock's first moment.

        Defaults to far enough in the past that the run ends about now,
        so freshly generated history lines up with the present.
        """
        assert self._start is not None  # set by __post_init__
        return self._start

    def moment_of(self, tick: int) -> datetime.datetime:
        return self.resolved_start() + datetime.timedelta(
            minutes=self.tick_minutes * tick
        )

    @property
    def tick_hours(self) -> float:
        return self.tick_minutes / 60.0
