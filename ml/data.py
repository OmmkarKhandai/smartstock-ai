"""Turning the transaction ledger into a demand series.

The ledger is a list of events at irregular times. A forecaster needs a
regular grid, so this bins sales into fixed buckets per (machine,
product) pair.

Two details that decide whether the numbers mean anything:

**Empty buckets must be zeros, not gaps.** An hour with no sales is real
information — it is a zero, not missing data. Dropping those hours would
teach a model that demand is never low, and it would then forecast a
busy afternoon at four in the morning.

**Sales are negative in the ledger** (signed deltas, see the backend's
inventory engine), so demand is the negated sum of sale rows. Restocks
and adjustments are excluded: they are stock arriving or being
corrected, not customers buying.

**Demand is sales plus what could not be served.** Sales alone are
censored — a customer who found an empty slot leaves no transaction —
so a model fitted on them under-forecasts exactly the machines that keep
running dry. The `unmet_demand` rows are added back into their hour,
which is what makes this a demand series rather than a sales series.

Bucketing is on `occurred_at`, never `created_at`. A machine that was
offline reports its sales late, and `created_at` would file all of them
at the sync — which is exactly what happened before that column existed:
a simulated day of sales arrived inside eight seconds of wall clock.
"""

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

BUCKET = datetime.timedelta(hours=1)


@dataclass(frozen=True)
class SeriesKey:
    """What a single time series is about."""

    machine_id: str
    product_id: str


@dataclass
class DemandSeries:
    """Hourly observed sales for one machine-and-product pair.

    `quantities[i]` is the demand in the bucket starting at
    `start + i * bucket`.
    """

    key: SeriesKey
    start: datetime.datetime
    bucket: datetime.timedelta
    quantities: list[float] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.quantities)

    def moment_of(self, index: int) -> datetime.datetime:
        return self.start + self.bucket * index

    def moments(self) -> list[datetime.datetime]:
        return [self.moment_of(i) for i in range(len(self.quantities))]

    @property
    def total(self) -> float:
        return sum(self.quantities)

    @property
    def mean(self) -> float:
        return self.total / len(self.quantities) if self.quantities else 0.0

    @property
    def zero_fraction(self) -> float:
        """Share of buckets with no sales at all.

        Worth looking at before trusting a forecast: a series that is 90%
        zeros is mostly telling you about stockouts and closing hours,
        not about demand.
        """
        if not self.quantities:
            return 0.0
        return sum(1 for q in self.quantities if q == 0) / len(self.quantities)


def floor_to_bucket(
    moment: datetime.datetime, bucket: datetime.timedelta = BUCKET
) -> datetime.datetime:
    """Snap a timestamp down to the start of its bucket."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    moment = moment.astimezone(datetime.timezone.utc)
    seconds = int(bucket.total_seconds())
    epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
    elapsed = int((moment - epoch).total_seconds())
    return epoch + datetime.timedelta(seconds=elapsed - elapsed % seconds)


def parse_moment(value: str) -> datetime.datetime:
    """Read an API timestamp, assuming UTC when no zone is given."""
    moment = datetime.datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc)


def build_demand_series(
    transactions: Iterable[dict],
    *,
    bucket: datetime.timedelta = BUCKET,
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
    unmet: Iterable[dict] | None = None,
) -> dict[SeriesKey, DemandSeries]:
    """Bin sale rows into one regular series per machine-and-product.

    `start` and `end` pin the grid. Without them the grid spans the data,
    which means two runs over different windows produce series that do
    not line up.

    `unmet` is what makes the series *demand* rather than *sales*. Pass
    the rows from GET /unmet-demand and the units that could not be
    served are added back into their hour, so a machine that ran dry
    stops looking like a machine nobody wanted anything from. Leave it
    out and the series is censored — which is what it was before the
    unmet_demand table existed.
    """
    sales = [t for t in transactions if t["type"] == "sale"]
    unmet_rows = list(unmet or [])
    if not sales and not unmet_rows:
        return {}

    # (row, moment, units) for both kinds of observation. A sale is
    # stored as a negative delta, so its magnitude is the units sold;
    # unmet demand is already a positive count of units not served.
    observations = [
        (row, parse_moment(row["occurred_at"]), abs(float(row["quantity"])))
        for row in sales
    ] + [
        (row, parse_moment(row["occurred_at"]), float(row["units"]))
        for row in unmet_rows
    ]

    moments = [moment for _row, moment, _units in observations]
    grid_start = floor_to_bucket(start or min(moments), bucket)
    grid_end = floor_to_bucket(end or max(moments), bucket) + bucket
    bucket_count = max(1, int((grid_end - grid_start) / bucket))

    series: dict[SeriesKey, DemandSeries] = {}
    for row, moment, units in observations:
        if not (grid_start <= moment < grid_end):
            continue
        key = SeriesKey(machine_id=row["machine_id"], product_id=row["product_id"])
        if key not in series:
            # Pre-filled with zeros: an hour with no sales is a zero, not
            # a hole. See the module docstring.
            series[key] = DemandSeries(
                key=key,
                start=grid_start,
                bucket=bucket,
                quantities=[0.0] * bucket_count,
            )
        index = int((moment - grid_start) / bucket)
        series[key].quantities[index] += units

    return series


def train_test_split(
    series: DemandSeries, test_buckets: int
) -> tuple[DemandSeries, DemandSeries]:
    """Split a series in time order, never at random.

    Shuffling a time series lets the model see the future while training,
    which produces a wonderful score and a useless forecast.
    """
    if test_buckets <= 0 or test_buckets >= len(series):
        raise ValueError(
            f"test_buckets must be between 1 and {len(series) - 1}, got {test_buckets}"
        )

    cut = len(series) - test_buckets
    train = DemandSeries(
        key=series.key,
        start=series.start,
        bucket=series.bucket,
        quantities=series.quantities[:cut],
    )
    test = DemandSeries(
        key=series.key,
        start=series.moment_of(cut),
        bucket=series.bucket,
        quantities=series.quantities[cut:],
    )
    return train, test
