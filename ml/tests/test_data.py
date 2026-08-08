"""Tests for turning the ledger into demand series."""

import datetime

import pytest

from ml.data import (
    DemandSeries,
    SeriesKey,
    build_demand_series,
    floor_to_bucket,
    train_test_split,
)

HOUR = datetime.timedelta(hours=1)
BASE = datetime.datetime(2026, 8, 3, 0, 0, tzinfo=datetime.timezone.utc)


def sale(hours: float, quantity: int, machine="m1", product="p1", type_="sale"):
    """A ledger row as the API returns it — sales are negative deltas."""
    return {
        "machine_id": machine,
        "product_id": product,
        "type": type_,
        "quantity": -quantity if type_ == "sale" else quantity,
        # Event time, not write time — see ml.data's module docstring.
        "occurred_at": (BASE + datetime.timedelta(hours=hours)).isoformat(),
    }


def test_floor_to_bucket_snaps_down_to_the_hour():
    moment = datetime.datetime(2026, 8, 3, 14, 37, 12, tzinfo=datetime.timezone.utc)

    assert floor_to_bucket(moment) == datetime.datetime(
        2026, 8, 3, 14, 0, tzinfo=datetime.timezone.utc
    )


def test_a_naive_timestamp_is_treated_as_utc():
    naive = datetime.datetime(2026, 8, 3, 14, 37)

    assert floor_to_bucket(naive).tzinfo == datetime.timezone.utc


def test_sales_are_summed_into_hourly_buckets():
    rows = [sale(0.1, 2), sale(0.9, 3), sale(1.5, 4)]

    series = build_demand_series(rows, start=BASE, end=BASE + 2 * HOUR)

    assert series[SeriesKey("m1", "p1")].quantities == [5.0, 4.0, 0.0]


def test_negative_ledger_quantities_become_positive_demand():
    """A sale of 3 is stored as -3 and is 3 units of demand."""
    series = build_demand_series([sale(0, 3)], start=BASE, end=BASE)

    assert series[SeriesKey("m1", "p1")].quantities[0] == 3.0


def test_hours_with_no_sales_are_zeros_not_gaps():
    """Dropping quiet hours would teach a model demand is never low."""
    rows = [sale(0, 5), sale(3, 5)]

    series = build_demand_series(rows, start=BASE, end=BASE + 3 * HOUR)

    assert series[SeriesKey("m1", "p1")].quantities == [5.0, 0.0, 0.0, 5.0]


def test_restocks_and_adjustments_are_excluded():
    """Stock arriving is not a customer buying."""
    rows = [
        sale(0, 4),
        sale(0, 100, type_="restock"),
        sale(0, 50, type_="adjustment"),
    ]

    series = build_demand_series(rows, start=BASE, end=BASE)

    assert series[SeriesKey("m1", "p1")].quantities == [4.0]


def test_each_machine_and_product_gets_its_own_series():
    rows = [
        sale(0, 1, machine="m1", product="p1"),
        sale(0, 2, machine="m1", product="p2"),
        sale(0, 3, machine="m2", product="p1"),
    ]

    series = build_demand_series(rows, start=BASE, end=BASE)

    assert len(series) == 3
    assert series[SeriesKey("m1", "p2")].quantities == [2.0]
    assert series[SeriesKey("m2", "p1")].quantities == [3.0]


def test_all_series_share_one_grid():
    """Otherwise series from different machines would not line up."""
    rows = [sale(0, 1, machine="m1"), sale(5, 1, machine="m2")]

    series = build_demand_series(rows, start=BASE, end=BASE + 5 * HOUR)

    lengths = {len(s) for s in series.values()}
    starts = {s.start for s in series.values()}
    assert lengths == {6}
    assert starts == {BASE}


def test_rows_outside_the_window_are_ignored():
    rows = [sale(-5, 99), sale(1, 3), sale(100, 99)]

    series = build_demand_series(rows, start=BASE, end=BASE + 2 * HOUR)

    assert series[SeriesKey("m1", "p1")].total == 3.0


def unmet(hours: float, units: int, machine="m1", product="p1"):
    """An unmet-demand row as GET /unmet-demand returns it."""
    return {
        "machine_id": machine,
        "product_id": product,
        "units": units,
        "occurred_at": (BASE + datetime.timedelta(hours=hours)).isoformat(),
    }


def test_unmet_demand_is_added_back_into_its_hour():
    """Sales alone are censored; demand is sales plus what was not served."""
    series = build_demand_series(
        [sale(0, 3)], start=BASE, end=BASE + 1 * HOUR, unmet=[unmet(0, 5)]
    )

    assert series[SeriesKey("m1", "p1")].quantities == [8.0, 0.0]


def test_an_hour_with_only_unmet_demand_is_not_zero():
    """A machine that ran dry all afternoon wanted plenty, and sold none."""
    series = build_demand_series(
        [sale(0, 1)], start=BASE, end=BASE + 2 * HOUR, unmet=[unmet(2, 6)]
    )

    assert series[SeriesKey("m1", "p1")].quantities == [1.0, 0.0, 6.0]


def test_without_unmet_rows_the_series_is_just_sales():
    """The old, censored behaviour — still what you get if you don't pass it."""
    series = build_demand_series([sale(0, 3)], start=BASE, end=BASE)

    assert series[SeriesKey("m1", "p1")].quantities == [3.0]


def test_unmet_demand_for_a_machine_with_no_sales_still_makes_a_series():
    series = build_demand_series(
        [sale(0, 1, machine="m1")],
        start=BASE,
        end=BASE,
        unmet=[unmet(0, 4, machine="m2")],
    )

    assert series[SeriesKey("m2", "p1")].quantities == [4.0]


def test_unmet_rows_outside_the_window_are_ignored():
    series = build_demand_series(
        [sale(0, 1)], start=BASE, end=BASE, unmet=[unmet(50, 99)]
    )

    assert series[SeriesKey("m1", "p1")].total == 1.0


def test_no_sales_gives_no_series():
    assert build_demand_series([]) == {}
    assert build_demand_series([sale(0, 5, type_="restock")]) == {}


def test_zero_fraction_reports_quiet_hours():
    rows = [sale(0, 1), sale(3, 1)]

    series = build_demand_series(rows, start=BASE, end=BASE + 3 * HOUR)

    assert series[SeriesKey("m1", "p1")].zero_fraction == 0.5


def test_mean_and_total():
    rows = [sale(0, 4), sale(1, 2)]

    series = build_demand_series(rows, start=BASE, end=BASE + 1 * HOUR)

    assert series[SeriesKey("m1", "p1")].total == 6.0
    assert series[SeriesKey("m1", "p1")].mean == 3.0


def test_moments_step_by_the_bucket():
    series = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [0.0, 0.0, 0.0])

    assert series.moments() == [BASE, BASE + HOUR, BASE + 2 * HOUR]


# --- splitting ----------------------------------------------------------


def test_split_keeps_time_order():
    series = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [1.0, 2.0, 3.0, 4.0, 5.0])

    train, test = train_test_split(series, test_buckets=2)

    assert train.quantities == [1.0, 2.0, 3.0]
    assert test.quantities == [4.0, 5.0]


def test_the_test_split_starts_where_train_ends():
    series = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [1.0] * 5)

    train, test = train_test_split(series, test_buckets=2)

    assert test.start == BASE + 3 * HOUR
    assert train.start == BASE


def test_an_impossible_split_is_rejected():
    series = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [1.0, 2.0, 3.0])

    with pytest.raises(ValueError):
        train_test_split(series, test_buckets=0)
    with pytest.raises(ValueError):
        train_test_split(series, test_buckets=3)
