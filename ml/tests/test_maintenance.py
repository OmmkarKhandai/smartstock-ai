"""Tests for degradation detection."""

import datetime
import random

from ml.alerts import MAINTENANCE_ALERT_TYPE, maintenance_alerts_to_raise
from ml.maintenance import (
    MIN_READINGS,
    MONITORED_SENSORS,
    assess_machine,
    assess_sensor,
)

BASE = datetime.datetime(2026, 8, 3, tzinfo=datetime.timezone.utc)
HOUR = datetime.timedelta(hours=1)


def readings(values: list[float], sensor="temperature_c", machine="m1") -> list[dict]:
    return [
        {
            "machine_id": machine,
            "sensor_type": sensor,
            "value": value,
            "recorded_at": (BASE + index * HOUR).isoformat(),
        }
        for index, value in enumerate(values)
    ]


def steady(count: int = 200, level: float = 4.0, noise: float = 0.3, seed: int = 1):
    rng = random.Random(seed)
    return [level + rng.gauss(0, noise) for _ in range(count)]


def drifting(
    count: int = 200,
    level: float = 4.0,
    rise: float = 9.0,
    seed: int = 1,
    noise: float = 0.3,
):
    """A chiller sliding from `level` up to `level + rise` over the window.

    The slide starts at the first reading, as it does in the simulator —
    which is the awkward case, because the baseline window then contains
    part of the degradation.
    """
    rng = random.Random(seed)
    return [level + rise * (i / count) + rng.gauss(0, noise) for i in range(count)]


def series(values: list[float]) -> list[tuple[datetime.datetime, float]]:
    return [(BASE + i * HOUR, v) for i, v in enumerate(values)]


# --- the basic judgement ------------------------------------------------


def test_a_steady_sensor_is_not_flagged():
    assessment = assess_sensor("m1", "temperature_c", series(steady()))

    assert assessment is not None
    assert assessment.drifting is False
    assert assessment.severity is None


def test_a_drifting_sensor_is_flagged():
    assessment = assess_sensor("m1", "temperature_c", series(drifting()))

    assert assessment.drifting is True
    assert assessment.severity == "critical"
    assert assessment.shift_z > 8


def test_the_baseline_reflects_early_behaviour_not_the_whole_window():
    """Otherwise the drift pollutes the very norm it is measured against."""
    assessment = assess_sensor("m1", "temperature_c", series(drifting()))

    assert 3.5 < assessment.baseline < 5.5
    assert assessment.recent > 10.0


def test_a_mild_drift_is_a_warning_not_a_critical():
    assessment = assess_sensor(
        "m1", "temperature_c", series(drifting(rise=2.0, seed=5))
    )

    assert assessment.severity == "warning"


def test_a_falling_sensor_is_detected_too():
    falling = [12.0 - 8.0 * (i / 200) for i in range(200)]

    assessment = assess_sensor("m1", "temperature_c", series(falling))

    assert assessment.drifting is True
    assert assessment.shift_z < 0
    assert assessment.slope_per_hour < 0


def test_a_shift_without_a_matching_trend_is_ignored():
    """One odd afternoon is not a failing compressor."""
    values = steady(200)
    values[100:110] = [40.0] * 10  # a brief spike, then back to normal

    assessment = assess_sensor("m1", "temperature_c", series(values))

    assert assessment.drifting is False


def test_too_few_readings_gives_no_verdict_rather_than_a_guess():
    assert assess_sensor("m1", "temperature_c", series(steady(MIN_READINGS - 1))) is None


def test_a_pinned_sensor_does_not_divide_by_zero():
    """MAD is exactly zero when every reading is identical."""
    flat = [5.0] * 100 + [5.0] * 100

    assessment = assess_sensor("m1", "temperature_c", series(flat))

    assert assessment.shift_z == 0.0


def test_noise_is_estimated_from_steps_not_from_the_window_spread():
    """The drift must not be allowed to inflate its own yardstick.

    Measured against how far the baseline window spans, a real slide
    scores a fraction of what it should — which is how slow degradation
    escapes notice.
    """
    import statistics

    values = drifting(noise=0.3)
    assessment = assess_sensor("m1", "temperature_c", series(values))

    # The true noise the series was built with.
    assert abs(assessment.scale - 0.3) < 0.1

    baseline_window = values[: int(len(values) * 0.25)]
    window_spread = statistics.pstdev(baseline_window)
    naive_z = (assessment.recent - assessment.baseline) / window_spread

    assert window_spread > assessment.scale * 2  # the trap
    assert assessment.shift_z > naive_z * 2  # what avoiding it buys


# --- machine level ------------------------------------------------------


def test_activity_sensors_are_not_monitored():
    """weight_kg falls all day as stock sells; that is a sale, not a fault."""
    assert "weight_kg" not in MONITORED_SENSORS
    assert "door_open_seconds" not in MONITORED_SENSORS

    emptying_shelf = readings(
        [30.0 - 25.0 * (i / 200) for i in range(200)], sensor="weight_kg"
    )
    health = assess_machine("m1", "SHELF-01", emptying_shelf)

    assert health.assessments == []
    assert health.severity is None


def test_a_machine_is_judged_by_its_worst_sensor():
    # Vibration noise matches the simulator's spec (0.04), not a
    # chiller's — judging a small-scale sensor by a large-scale sensor's
    # noise would bury the signal.
    rows = readings(steady(), sensor="temperature_c") + readings(
        drifting(level=0.35, rise=1.3, noise=0.04), sensor="compressor_vibration"
    )

    health = assess_machine("m1", "VM-01", rows)

    assert health.severity is not None
    assert health.worst.sensor_type == "compressor_vibration"


def test_a_healthy_machine_says_so():
    health = assess_machine("m1", "VM-01", readings(steady()))

    assert health.severity is None
    assert "healthy" in health.message()


def test_the_message_names_the_machine_and_what_moved():
    health = assess_machine("m1", "VM-02", readings(drifting()))

    message = health.message()
    assert "VM-02" in message
    assert "temperature_c" in message
    assert "risen" in message


def test_unknown_sensor_types_are_ignored():
    health = assess_machine("m1", "VM-01", readings(drifting(), sensor="mystery"))

    assert health.assessments == []


def test_a_machine_with_no_readings_is_not_a_crash():
    health = assess_machine("m1", "VM-01", [])

    assert health.assessments == []
    assert health.severity is None


# --- alerts -------------------------------------------------------------


def test_a_drifting_machine_produces_an_alert():
    health = assess_machine("m1", "VM-02", readings(drifting()))

    wanted = maintenance_alerts_to_raise([health], open_alerts=[])

    assert len(wanted) == 1
    assert wanted[0]["alert_type"] == MAINTENANCE_ALERT_TYPE
    assert wanted[0]["severity"] == "critical"
    assert wanted[0]["machine_id"] == "m1"


def test_a_healthy_machine_produces_nothing():
    health = assess_machine("m1", "VM-01", readings(steady()))

    assert maintenance_alerts_to_raise([health], open_alerts=[]) == []


def test_an_open_drift_alert_suppresses_a_repeat():
    health = assess_machine("m1", "VM-02", readings(drifting()))
    already = [
        {"alert_type": MAINTENANCE_ALERT_TYPE, "machine_id": "m1", "status": "open"}
    ]

    assert maintenance_alerts_to_raise([health], already) == []


def test_a_low_stock_alert_does_not_suppress_a_drift_alert():
    health = assess_machine("m1", "VM-02", readings(drifting()))
    already = [
        {"alert_type": "low_stock_forecast", "machine_id": "m1", "status": "open"}
    ]

    assert len(maintenance_alerts_to_raise([health], already)) == 1
