"""Tests for the stock estimator (M11 step 4)."""

import datetime

from ml.estimate import (
    Basis,
    consumed_seasonal,
    estimate_position,
    hourly_rate,
    seasonal_rates,
)

UTC = datetime.timezone.utc
OPEN = set(range(8, 20))


def _sales(start, per_hour, hours):
    """One sale row per hour, `per_hour` units each."""
    return [
        (start + datetime.timedelta(hours=i), float(per_hour)) for i in range(hours)
    ]


def _estimate(**overrides):
    now = datetime.datetime(2026, 8, 11, 16, 0, tzinfo=UTC)
    counted_at = now - datetime.timedelta(hours=4)
    history_start = now - datetime.timedelta(days=5)
    kwargs = dict(
        machine_id="m1",
        storage_position_id="p1",
        product_id="rice",
        machine_name="Counter",
        product_sku="RICE-25",
        basis=Basis(units=50.0, at=counted_at, check_id="c1"),
        recorded=50.0,
        sales=_sales(history_start.replace(hour=8), 2, 60),
        history_start=history_start,
        now=now,
    )
    kwargs.update(overrides)
    return estimate_position(**kwargs)


def test_no_history_means_no_estimate():
    """A guess borrowed from the fleet average would defeat the point."""
    assert _estimate(sales=[]) is None


def test_the_naive_floor_assumes_nothing_sold():
    estimate = _estimate(method="since_count")

    assert estimate is not None
    assert estimate.estimated == 50.0


def test_a_seasonal_estimate_sits_below_the_records():
    """The whole idea: unrecorded sales mean less is there than recorded."""
    estimate = _estimate()

    assert estimate is not None
    assert estimate.estimated < estimate.recorded
    assert estimate.lower <= estimate.estimated <= estimate.upper


def test_the_interval_widens_with_elapsed_time():
    now = datetime.datetime(2026, 8, 11, 16, 0, tzinfo=UTC)
    history_start = now - datetime.timedelta(days=5)
    sales = _sales(history_start.replace(hour=8), 2, 60)

    fresh = _estimate(
        basis=Basis(50.0, now - datetime.timedelta(hours=2), "c1"),
        sales=sales,
        now=now,
    )
    stale = _estimate(
        basis=Basis(50.0, now - datetime.timedelta(days=3), "c1"),
        sales=sales,
        now=now,
    )

    assert fresh is not None and stale is not None
    fresh_width = fresh.upper - fresh.lower
    stale_width = stale.upper - stale.lower
    assert stale_width > fresh_width


def test_an_estimate_never_goes_negative():
    """Selling more than was counted means empty, not minus nine kg."""
    now = datetime.datetime(2026, 8, 11, 16, 0, tzinfo=UTC)
    history_start = now - datetime.timedelta(days=5)

    estimate = _estimate(
        basis=Basis(units=1.0, at=now - datetime.timedelta(days=3), check_id="c1"),
        sales=_sales(history_start.replace(hour=8), 20, 60),
        now=now,
    )

    assert estimate is not None
    assert estimate.estimated == 0.0
    assert estimate.lower == 0.0


def test_records_inside_the_interval_are_not_worth_counting():
    """The ledger being one plausible answer is not a discrepancy."""
    estimate = _estimate(method="since_count")

    assert estimate is not None
    assert estimate.recorded == estimate.estimated
    assert estimate.worth_counting is False


def test_records_far_above_the_interval_are_worth_counting():
    estimate = _estimate(
        basis=Basis(50.0, datetime.datetime(2026, 8, 8, 8, 0, tzinfo=UTC), "c1"),
        recorded=50.0,
    )

    assert estimate is not None
    assert estimate.worth_counting is True
    assert estimate.drift > 0


def test_recorded_arrivals_are_added_back():
    """The bug step 5 found.

    Deliveries are written down even in a shop that writes down no
    sales — a sack comes with a bill. Ignoring them made every estimate
    stale the moment a shelf was refilled, and scored the models worse
    than assuming nothing had happened at all.
    """
    without = _estimate()
    with_delivery = _estimate(additions=25.0)

    assert without is not None and with_delivery is not None
    assert with_delivery.estimated == without.estimated + 25.0


def test_a_rate_needs_more_than_a_couple_of_sales():
    now = datetime.datetime(2026, 8, 11, 16, 0, tzinfo=UTC)
    two = _sales(now - datetime.timedelta(hours=3), 1, 2)

    assert hourly_rate(two, OPEN, now - datetime.timedelta(days=1), now) is None
    assert seasonal_rates(two, OPEN) is None


def test_seasonal_rates_are_per_day_not_per_row():
    """Three sales in one hour is one hour of trade, not three."""
    day_one = datetime.datetime(2026, 8, 10, 9, 0, tzinfo=UTC)
    day_two = datetime.datetime(2026, 8, 11, 9, 0, tzinfo=UTC)
    sales = [
        (day_one, 1.0),
        (day_one + datetime.timedelta(minutes=10), 1.0),
        (day_one + datetime.timedelta(minutes=20), 1.0),
        (day_two, 3.0),
        (day_two + datetime.timedelta(minutes=30), 3.0),
    ]

    rates = seasonal_rates(sales, OPEN)

    assert rates is not None
    # 9 units across two days observed in hour 9 -> 4.5 per day, not 1.8
    # per row.
    assert rates[9] == 4.5


def test_closed_hours_consume_nothing():
    """A shop shut overnight sells nothing overnight."""
    rates = {hour: 2.0 for hour in OPEN}
    start = datetime.datetime(2026, 8, 10, 20, 0, tzinfo=UTC)  # closing
    end = datetime.datetime(2026, 8, 11, 8, 0, tzinfo=UTC)  # opening

    assert consumed_seasonal(rates, start, end, OPEN) == 0.0


def test_consumption_follows_the_hour_of_day():
    """A busy lunch hour eats more than a quiet morning one."""
    rates = {9: 1.0, 13: 10.0}
    hours = {9, 13}

    morning = consumed_seasonal(
        rates,
        datetime.datetime(2026, 8, 11, 9, 0, tzinfo=UTC),
        datetime.datetime(2026, 8, 11, 10, 0, tzinfo=UTC),
        hours,
    )
    lunch = consumed_seasonal(
        rates,
        datetime.datetime(2026, 8, 11, 13, 0, tzinfo=UTC),
        datetime.datetime(2026, 8, 11, 14, 0, tzinfo=UTC),
        hours,
    )

    assert morning == 1.0
    assert lunch == 10.0
