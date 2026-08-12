"""Tests for the recording-gap baseline (M11 step 3)."""

import datetime

from ml.staleness import (
    MIN_GAPS,
    STALENESS_ALERT_TYPE,
    assess_location,
    gaps_in_hours,
    percentile,
    staleness_alerts_to_raise,
)
from ml.trading_hours import active_hours_between, open_hours

NOW = datetime.datetime(2026, 8, 11, 18, 0, tzinfo=datetime.timezone.utc)


def _every(hours: float, count: int, ending: datetime.datetime = NOW):
    """`count` entries, `hours` apart, the last one at `ending`."""
    return [ending - datetime.timedelta(hours=hours * i) for i in range(count)]


def test_percentile_never_invents_a_value():
    """Quoted back to a person as "usually goes at most N hours", so it
    has to be a gap that actually happened."""
    gaps = [1.0, 2.0, 3.0, 10.0]

    assert percentile(gaps, 0.95) == 10.0
    assert percentile(gaps, 0.5) == 2.0
    assert percentile(gaps, 0.0) == 1.0


def test_gaps_are_measured_in_time_order_whatever_order_they_arrive():
    times = [
        NOW,
        NOW - datetime.timedelta(hours=3),
        NOW - datetime.timedelta(hours=1),
    ]

    assert gaps_in_hours(times, hours=set(range(24))) == [2.0, 1.0]


def test_open_hours_ignore_a_one_off_night_delivery():
    """One 3am entry must not make 3am a trading hour forever."""
    trading = [
        NOW.replace(hour=10) - datetime.timedelta(days=d, minutes=15 * i)
        for d in range(5)
        for i in range(4)
    ]
    one_night_delivery = [NOW.replace(hour=3) - datetime.timedelta(days=2)]

    hours = open_hours(trading + one_night_delivery)

    assert 3 not in hours
    assert 9 in hours or 10 in hours


def test_closed_hours_do_not_count_towards_quiet_time():
    """The whole mechanism, in one assertion."""
    open_9_to_5 = set(range(9, 17))
    start = NOW.replace(hour=16, minute=0)  # an hour before closing

    # 16:00 to 10:00 next day: one open hour today, one this morning.
    elapsed = active_hours_between(
        start, start + datetime.timedelta(hours=18), open_9_to_5
    )

    assert elapsed == 2.0


def test_a_location_with_too_little_history_gets_no_opinion():
    report = assess_location("m1", "Counter", _every(1, MIN_GAPS - 1), NOW)

    assert report.hours_since_last is None
    assert report.severity is None
    assert "not enough history" in report.describe()


def test_a_busy_counter_recording_normally_is_not_stale():
    report = assess_location("m1", "Counter", _every(0.5, 40), NOW)

    assert report.is_stale is False
    assert report.severity is None


def test_a_busy_counter_gone_quiet_is_flagged():
    """Every half hour all day, then nothing since this morning."""
    entries = _every(0.5, 40, ending=NOW - datetime.timedelta(hours=9))

    report = assess_location("m1", "Counter", entries, NOW)

    assert report.is_stale is True
    assert report.severity == "critical"
    assert "nothing recorded for 6.0 trading hours" in report.message()


def test_the_floor_stops_a_fast_counter_being_nagged():
    """A 95th-percentile gap of 30 minutes must not mean an alert 31
    minutes after the last entry."""
    entries = _every(0.5, 40, ending=NOW - datetime.timedelta(hours=2))

    report = assess_location("m1", "Counter", entries, NOW)

    assert report.threshold_hours == 3.0
    assert report.is_stale is False


def test_an_overnight_close_does_not_fire():
    """The case that broke the first version of this module.

    A shop trading every 15 minutes for 12 hours has ~280 daytime gaps
    and 5 overnight ones, so overnight is under 2% of the distribution
    and a 95th-percentile threshold never sees it. Counting only trading
    hours is what makes a quiet night cost nothing.
    """
    entries: list[datetime.datetime] = []
    first_open = (NOW - datetime.timedelta(days=6)).replace(hour=8, minute=0)
    for day in range(6):
        opening = first_open + datetime.timedelta(days=day)
        entries += [opening + datetime.timedelta(minutes=15 * i) for i in range(48)]

    # 3am, seven hours after closing: the middle of a normal night.
    now = entries[-1] + datetime.timedelta(hours=7)
    report = assess_location("m1", "Shop counter", entries, now)

    assert report.hours_since_last < 1.0
    assert report.is_stale is False


def test_the_same_shop_quiet_all_morning_does_fire():
    """The other half: silence during trading hours is the real signal."""
    entries: list[datetime.datetime] = []
    first_open = (NOW - datetime.timedelta(days=6)).replace(hour=8, minute=0)
    for day in range(6):
        opening = first_open + datetime.timedelta(days=day)
        entries += [opening + datetime.timedelta(minutes=15 * i) for i in range(48)]

    # Next morning, five hours into trading, still nothing recorded.
    now = (entries[-1] + datetime.timedelta(days=1)).replace(hour=13, minute=0)
    report = assess_location("m1", "Shop counter", entries, now)

    assert report.is_stale is True
    assert "trading hours" in report.message()


def test_a_slow_godown_is_judged_against_its_own_pace():
    """Twice a week is healthy here; three days silent is not alarming."""
    entries = _every(84, 20, ending=NOW - datetime.timedelta(days=3))

    report = assess_location("m1", "Godown", entries, NOW)

    assert report.is_stale is False


def test_an_open_alert_stops_a_second_one():
    entries = _every(0.5, 40, ending=NOW - datetime.timedelta(hours=9))
    report = assess_location("m1", "Counter", entries, NOW)

    first = staleness_alerts_to_raise([report], [])
    assert len(first) == 1
    assert first[0]["alert_type"] == STALENESS_ALERT_TYPE

    again = staleness_alerts_to_raise(
        [report],
        [{"alert_type": STALENESS_ALERT_TYPE, "machine_id": "m1"}],
    )
    assert again == []


def test_an_unrelated_open_alert_does_not_suppress_it():
    entries = _every(0.5, 40, ending=NOW - datetime.timedelta(hours=9))
    report = assess_location("m1", "Counter", entries, NOW)

    wanted = staleness_alerts_to_raise(
        [report], [{"alert_type": "sensor_drift", "machine_id": "m1"}]
    )

    assert len(wanted) == 1
