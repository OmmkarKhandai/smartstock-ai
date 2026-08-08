"""Tests for turning forecasts into low-stock alerts."""

import datetime

from ml.alerts import ALERT_TYPE, alerts_to_raise, project_stockout

BASE = datetime.datetime(2026, 8, 3, 8, 0, tzinfo=datetime.timezone.utc)


def projection(units_on_hand: float, forecast: list[float], machine="m1"):
    return project_stockout(
        machine_id=machine,
        product_id="p1",
        machine_name="VM-01",
        product_sku="COLA-330",
        units_on_hand=units_on_hand,
        forecast=forecast,
        start=BASE,
    )


# --- projection ---------------------------------------------------------


def test_stock_that_outlasts_the_horizon_has_no_stockout():
    result = projection(1000, [1.0] * 24)

    assert result.hours_until_empty is None
    assert result.severity is None


def test_stock_runs_out_when_the_forecast_consumes_it():
    result = projection(10, [5.0] * 24)

    assert result.hours_until_empty == 2.0


def test_the_emptying_hour_is_interpolated():
    """3 units against 6/hour is half an hour, not a whole one."""
    result = projection(3, [6.0] * 24)

    assert result.hours_until_empty == 0.5


def test_an_already_empty_machine_empties_immediately():
    result = projection(0, [4.0] * 24)

    assert result.hours_until_empty == 0.0


def test_quiet_hours_push_the_stockout_later():
    """Three zero-demand hours delay it, then hour 3 drains all 4 units.

    So stock reaches zero at the *end* of hour 3, four hours from now —
    not at its start.
    """
    result = projection(4, [0.0, 0.0, 0.0, 4.0] + [1.0] * 20)

    assert result.hours_until_empty == 4.0


def test_a_forecast_of_no_demand_never_empties():
    result = projection(1, [0.0] * 24)

    assert result.hours_until_empty is None


# --- severity -----------------------------------------------------------


def test_emptying_within_four_hours_is_critical():
    assert projection(6, [2.0] * 24).severity == "critical"


def test_emptying_within_twelve_hours_is_a_warning():
    assert projection(16, [2.0] * 24).severity == "warning"


def test_emptying_beyond_twelve_hours_is_only_info():
    assert projection(40, [2.0] * 24).severity == "info"


def test_severity_follows_urgency_not_size():
    """Short by 5 or by 50 — what matters is how soon."""
    small = projection(4, [2.0] * 24)
    large = projection(4, [50.0] * 24)

    assert small.severity == large.severity == "critical"


# --- messages -----------------------------------------------------------


def test_the_message_names_the_machine_the_product_and_the_time():
    message = projection(10, [5.0] * 24).message()

    assert "VM-01" in message
    assert "COLA-330" in message
    assert "2 hours" in message


def test_a_soon_stockout_reads_as_under_an_hour():
    assert "under an hour" in projection(1, [10.0] * 24).message()


def test_a_healthy_machine_reads_as_having_enough():
    message = projection(1000, [1.0] * 24).message()

    assert "enough" in message
    assert "24 hours" in message


# --- which alerts to raise ---------------------------------------------


def test_urgent_projections_become_alerts():
    wanted = alerts_to_raise([projection(6, [2.0] * 24)], open_alerts=[])

    assert len(wanted) == 1
    assert wanted[0]["alert_type"] == ALERT_TYPE
    assert wanted[0]["severity"] == "critical"
    assert wanted[0]["machine_id"] == "m1"


def test_healthy_projections_raise_nothing():
    assert alerts_to_raise([projection(1000, [1.0] * 24)], open_alerts=[]) == []


def test_info_projections_are_skipped_by_default():
    """Otherwise every machine with a week of stock raises an alert."""
    assert alerts_to_raise([projection(40, [2.0] * 24)], open_alerts=[]) == []


def test_info_projections_can_be_opted_into():
    wanted = alerts_to_raise(
        [projection(40, [2.0] * 24)], open_alerts=[], include_info=True
    )

    assert [a["severity"] for a in wanted] == ["info"]


def test_a_machine_with_an_open_alert_is_not_warned_again():
    """An hourly job must not produce a wall of identical warnings."""
    already = [{"alert_type": ALERT_TYPE, "machine_id": "m1", "status": "open"}]

    assert alerts_to_raise([projection(6, [2.0] * 24)], already) == []


def test_an_open_alert_of_another_type_does_not_suppress_this_one():
    already = [{"alert_type": "sensor_anomaly", "machine_id": "m1", "status": "open"}]

    assert len(alerts_to_raise([projection(6, [2.0] * 24)], already)) == 1


def test_an_open_alert_on_another_machine_does_not_suppress_this_one():
    already = [{"alert_type": ALERT_TYPE, "machine_id": "m2", "status": "open"}]

    assert len(alerts_to_raise([projection(6, [2.0] * 24)], already)) == 1


def test_multiple_machines_each_get_their_own_alert():
    wanted = alerts_to_raise(
        [projection(6, [2.0] * 24, machine="m1"), projection(2, [2.0] * 24, machine="m2")],
        open_alerts=[],
    )

    assert {a["machine_id"] for a in wanted} == {"m1", "m2"}
