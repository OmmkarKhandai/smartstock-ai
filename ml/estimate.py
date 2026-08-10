"""Estimating what a manual location actually has left.

M11 step 4. The problem: a shopkeeper sells all day and records some of
it, so the ledger drifts *above* reality. Nothing is missing from the
data — the data is just incomplete, which is why no amount of checking
the ledger against itself can find the gap.

The idea is the one a shopkeeper already uses: *I filled that rice drum
on Monday, it's Thursday, it's probably half gone.* Formally — start
from the last physical count, subtract what this location usually sells
in the time since, and say how sure you are.

    estimate = last_count
             + stock recorded as arriving since
             - (consumption rate x elapsed trading hours)

Deliveries are added back because they *are* recorded even in a shop
that records no sales: a sack arrives with a bill and a supplier
expecting payment. Sales are the thing nobody writes down.

**Three models, so the comparison is possible.** M6 established that a
flexible model can lose to a simple one and that only a baseline
reveals it. So:

- `since_count`  assume nothing has sold since the count. The naive
                 floor: it is what a system with no model would say, and
                 anything that cannot beat it is not worth running.
- `flat_rate`    one average consumption rate per hour, learned from the
                 location's own recorded history.
- `seasonal`     the rate varies by hour of day and day of week, reusing
                 the same seasonal shape as M6's forecaster. A kirana
                 shop's rice moves differently at 8am and at 8pm.

**An interval, not a number.** The estimate is quoted as a range that
widens with elapsed time, because the uncertainty really does. Saying
"probably 8 to 14 kg, last counted three days ago" is honest; saying
"11.3 kg" is a fiction with decimals, and a shopkeeper who acts on the
decimals once and finds them wrong will never trust the number again.

**No history, no estimate.** A product nobody has recorded selling gets
`None`, not a guess borrowed from the fleet average. The whole value of
this is that it is about *this* shelf.

**It never writes to stock.** See ADR-004. Output goes to
`stock_estimates`, and the only action it can trigger is asking a person
to go and count.
"""

import datetime
from dataclasses import dataclass

from ml.staleness import active_hours_between, open_hours

# Roughly how much a location's sales in any one hour vary about their
# own average, as a fraction of that average. Calibrated against the
# simulator in step 5 rather than guessed at from theory.
RELATIVE_HOURLY_NOISE = 0.35

# Even a fresh count is not perfectly known an hour later. Keeps the
# band from collapsing to zero width and implying certainty.
MIN_BAND_UNITS = 0.5

# Fewer recorded sales than this and a rate would be noise wearing a
# decimal point.
MIN_SALES_FOR_RATE = 5


@dataclass(frozen=True)
class Basis:
    """Where an estimate starts from.

    A physical count when there is one, because a count is the only
    number nobody had to remember to write down. Falling back to the
    ledger is honest but weaker: the ledger is exactly what drifts.
    """

    units: float
    at: datetime.datetime
    check_id: str | None  # None means "started from the ledger"

    @property
    def from_a_count(self) -> bool:
        return self.check_id is not None


@dataclass(frozen=True)
class Estimate:
    machine_id: str
    storage_position_id: str
    product_id: str
    machine_name: str
    product_sku: str
    estimated: float
    lower: float
    upper: float
    recorded: float
    hours_since_basis: float
    method: str
    basis: Basis

    @property
    def drift(self) -> float:
        """How much fuller the records look than reality probably is."""
        return self.recorded - self.estimated

    @property
    def worth_counting(self) -> bool:
        """Is the disagreement big enough to be worth someone's time?

        The records have to sit outside the interval entirely. Inside it,
        the ledger is one of the plausible answers and there is nothing
        to report.
        """
        return self.recorded > self.upper or self.recorded < self.lower

    def describe(self) -> str:
        counted = (
            f"{self.hours_since_basis:.0f} trading hours since the last count"
            if self.basis.from_a_count
            else "never counted; measured from the ledger"
        )
        return (
            f"{self.estimated:.1f} ({self.lower:.1f}-{self.upper:.1f}), "
            f"records say {self.recorded:.1f} — {counted}"
        )


def hourly_rate(
    sales: list[tuple[datetime.datetime, float]],
    hours: set[int],
    window_start: datetime.datetime,
    window_end: datetime.datetime,
) -> float | None:
    """Average units sold per trading hour, from recorded sales."""
    if len(sales) < MIN_SALES_FOR_RATE:
        return None
    elapsed = active_hours_between(window_start, window_end, hours)
    if elapsed <= 0:
        return None
    return sum(units for _moment, units in sales) / elapsed


def seasonal_rates(
    sales: list[tuple[datetime.datetime, float]],
    hours: set[int],
) -> dict[int, float] | None:
    """Units per hour, per hour-of-day.

    Deliberately hour-of-day only, not hour-and-weekday. A fortnight of
    history gives two observations per (weekday, hour) cell, and an
    average of two is not a seasonal profile — it is two numbers. The
    daily shape is the part there is enough data to learn.
    """
    if len(sales) < MIN_SALES_FOR_RATE:
        return None

    totals: dict[int, float] = {}
    counts: dict[int, int] = {}
    days_seen: dict[int, set] = {}
    for moment, units in sales:
        if moment.hour not in hours:
            continue
        totals[moment.hour] = totals.get(moment.hour, 0.0) + units
        counts[moment.hour] = counts.get(moment.hour, 0) + 1
        days_seen.setdefault(moment.hour, set()).add(moment.date())

    if not totals:
        return None
    # Divide by days observed, not by number of sale rows: three sales in
    # one hour is one hour's worth of trade, not three.
    return {
        hour: totals[hour] / max(1, len(days_seen[hour])) for hour in totals
    }


def consumed_seasonal(
    rates: dict[int, float],
    start: datetime.datetime,
    end: datetime.datetime,
    hours: set[int],
) -> float:
    """Expected units sold between two moments, hour by hour."""
    if end <= start:
        return 0.0

    fallback = sum(rates.values()) / len(rates) if rates else 0.0
    total = 0.0
    cursor = start
    while cursor < end:
        boundary = (cursor + datetime.timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
        slice_end = min(boundary, end)
        if cursor.hour in hours:
            share = (slice_end - cursor).total_seconds() / 3600.0
            total += rates.get(cursor.hour, fallback) * share
        cursor = slice_end
    return total


def band(consumed: float, elapsed_hours: float) -> float:
    """Half-width of the interval around an estimate.

    If each trading hour's sales vary about their own average with
    relative spread k, then over N hours the *total* has spread
    k x rate x sqrt(N) — errors in independent hours partly cancel. The
    consumption itself is rate x N, so:

        band = k x consumed / sqrt(N)

    The first version of this multiplied by sqrt(N) instead of dividing,
    which made uncertainty grow as N^1.5 and gave a three-day-old
    estimate a +/-125 unit interval on a 50 unit shelf. A test caught it:
    an interval that wide swallows the records, so nothing is ever worth
    counting and the whole feature quietly does nothing.

    The band still *widens* in absolute terms as time passes, because
    `consumed` grows faster than sqrt(N). What shrinks is the band as a
    share of what has been consumed, which is the correct behaviour: one
    hour's trade is a coin toss, a week's trade averages out.
    """
    if elapsed_hours <= 0 or consumed <= 0:
        return MIN_BAND_UNITS
    return max(
        MIN_BAND_UNITS, RELATIVE_HOURLY_NOISE * consumed / (elapsed_hours**0.5)
    )


def estimate_position(
    *,
    machine_id: str,
    storage_position_id: str,
    product_id: str,
    machine_name: str,
    product_sku: str,
    basis: Basis,
    recorded: float,
    sales: list[tuple[datetime.datetime, float]],
    history_start: datetime.datetime,
    now: datetime.datetime,
    additions: float = 0.0,
    method: str = "seasonal",
) -> Estimate | None:
    """Estimate what is really at one position, or None if unknowable.

    `additions` is stock recorded as *arriving* since the basis — the
    restocks and upward adjustments. Deliveries are written down even in
    a shop that never writes down sales, because a sack of rice comes
    with a bill and a supplier expecting payment. Leaving them out was
    the first version's biggest error: every estimate went stale the
    moment a shelf was refilled, and the whole thing scored worse than
    assuming nothing had happened at all.
    """
    moments = [moment for moment, _units in sales]
    hours = open_hours(moments) if moments else set()
    elapsed = active_hours_between(basis.at, now, hours) if hours else 0.0

    if method == "since_count":
        consumed = 0.0
    else:
        if not hours:
            return None
        if method == "flat_rate":
            rate = hourly_rate(sales, hours, history_start, now)
            if rate is None:
                return None
            consumed = rate * elapsed
        else:
            rates = seasonal_rates(sales, hours)
            if rates is None:
                return None
            consumed = consumed_seasonal(rates, basis.at, now, hours)

    estimated = max(0.0, basis.units + additions - consumed)
    half = band(consumed, elapsed)
    return Estimate(
        machine_id=machine_id,
        storage_position_id=storage_position_id,
        product_id=product_id,
        machine_name=machine_name,
        product_sku=product_sku,
        estimated=estimated,
        lower=max(0.0, estimated - half),
        upper=estimated + half,
        recorded=recorded,
        hours_since_basis=elapsed,
        method=method,
        basis=basis,
    )
