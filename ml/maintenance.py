"""Predictive maintenance: spotting a machine on its way to failing.

**There are no failure labels.** Nothing in the schema records "this
machine broke on Tuesday", so there is nothing to train a classifier
against. Supervised failure prediction is not available, and pretending
otherwise would mean inventing labels.

What is available is the machine's own past. A chiller holding 4°C for a
week and now sitting at 11°C has changed, and change is detectable
without ever being told what failure looks like. So this compares each
machine against **its own earlier behaviour**, not against a fleet
average or a fixed threshold — a warehouse legitimately runs warmer than
a drinks fridge, and a fixed limit would either miss one or cry wolf on
the other.

Two decisions that make the difference between signal and noise:

**Noise is measured across successive readings, not across the window.**
The obvious yardstick — how much the baseline window varies — is mostly
the degradation itself when a machine is already sliding, so the drift
inflates the very number used to judge it. Differencing removes the
trend and leaves the noise. See `_noise_scale`.

**Only condition sensors are monitored.** `weight_kg` falls all day as
stock sells and `door_open_seconds` rises with customers; both trend
hard and neither means anything is wrong. Watching them would produce
confident alerts about machines that are simply busy.

A limitation worth stating: this detects *change*, so a machine already
broken at the start of the window looks stable and is missed. Catching
that needs absolute limits per sensor type, which is a configuration
question rather than a modelling one.
"""

import datetime
import statistics
from dataclasses import dataclass

# Sensors that say something about a machine's condition. Activity
# sensors are deliberately absent — see the module docstring.
MONITORED_SENSORS = ("temperature_c", "compressor_vibration", "humidity_pct")

# Robust z of the recent shift at which we call it.
WARNING_Z = 4.0
CRITICAL_Z = 8.0

# Below this many readings the medians are too shaky to trust. At hourly
# readings this is two days, which also leaves each window big enough to
# estimate noise from.
MIN_READINGS = 48

# Fractions of the history used as "what normal looked like" and "what it
# looks like now". The gap between them is deliberate: adjacent windows
# would share the transition and blur the very change being measured.
#
# The baseline stays narrow because degradation is rarely considerate
# enough to begin after the window ends — a wide one takes in the early
# part of the slide and reads it as normal.
BASELINE_FRACTION = 0.25
RECENT_FRACTION = 0.25

# MAD of exactly zero happens when a sensor is pinned to one value; a
# floor keeps the z-score finite instead of infinite.
MIN_SCALE = 1e-3

# 1/Φ⁻¹(3/4) — scales MAD to be comparable with a standard deviation.
_MAD_TO_SIGMA = 1.4826


@dataclass
class SensorAssessment:
    machine_id: str
    sensor_type: str
    baseline: float
    recent: float
    scale: float
    shift_z: float
    slope_per_hour: float
    readings: int

    @property
    def drifting(self) -> bool:
        """Has it moved, and is it still moving the same way?

        Both conditions matter. A shift without a matching trend is
        usually one odd afternoon; a trend without a shift is noise that
        happens to lean.
        """
        if abs(self.shift_z) < WARNING_Z:
            return False
        return (self.shift_z > 0) == (self.slope_per_hour > 0)

    @property
    def severity(self) -> str | None:
        if not self.drifting:
            return None
        return "critical" if abs(self.shift_z) >= CRITICAL_Z else "warning"

    def describe(self) -> str:
        direction = "risen" if self.shift_z > 0 else "fallen"
        return (
            f"{self.sensor_type} has {direction} from {self.baseline:.2f} "
            f"to {self.recent:.2f} ({abs(self.shift_z):.1f} sigma, "
            f"{self.slope_per_hour:+.3f}/h)"
        )


@dataclass
class MachineHealth:
    machine_id: str
    machine_name: str
    assessments: list[SensorAssessment]

    @property
    def worst(self) -> SensorAssessment | None:
        drifting = [a for a in self.assessments if a.drifting]
        return max(drifting, key=lambda a: abs(a.shift_z)) if drifting else None

    @property
    def severity(self) -> str | None:
        worst = self.worst
        return worst.severity if worst else None

    def message(self) -> str:
        worst = self.worst
        if worst is None:
            return f"{self.machine_name} looks healthy"
        return f"{self.machine_name}: {worst.describe()}"


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


def _noise_scale(values: list[float]) -> float:
    """Estimate the sensor's short-timescale noise, ignoring any trend.

    Taking the MAD of the values themselves would measure how far the
    window *spans*, which for a machine already degrading is mostly the
    degradation. That number is then used as the yardstick for judging
    the degradation — so the drift inflates its own denominator and
    hides itself. Measured on a chiller sliding 4C to 13C, it gave 1.17
    where the true noise was 0.30, deflating the signal fourfold.

    Successive differences fix it: a slow ramp adds a near-constant
    amount to each step, so the *spread* of the steps still reflects
    noise alone. Dividing by sqrt(2) undoes the variance doubling that
    differencing introduces.
    """
    if len(values) < 3:
        return MIN_SCALE
    steps = [b - a for a, b in zip(values, values[1:])]
    centre = statistics.median(steps)
    mad = statistics.median([abs(s - centre) for s in steps])
    return max(mad * _MAD_TO_SIGMA / (2 ** 0.5), MIN_SCALE)


def _slope_per_hour(
    moments: list[datetime.datetime], values: list[float]
) -> float:
    """Least-squares slope of value against elapsed hours."""
    if len(values) < 2:
        return 0.0
    origin = moments[0]
    hours = [(m - origin).total_seconds() / 3600.0 for m in moments]
    mean_x = sum(hours) / len(hours)
    mean_y = sum(values) / len(values)
    denominator = sum((x - mean_x) ** 2 for x in hours)
    if denominator == 0:
        return 0.0
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(hours, values))
    return numerator / denominator


def assess_sensor(
    machine_id: str,
    sensor_type: str,
    readings: list[tuple[datetime.datetime, float]],
) -> SensorAssessment | None:
    """Compare a sensor's recent behaviour against its own earlier norm."""
    if len(readings) < MIN_READINGS:
        return None

    ordered = sorted(readings, key=lambda r: r[0])
    moments = [m for m, _ in ordered]
    values = [v for _, v in ordered]

    baseline_end = int(len(values) * BASELINE_FRACTION)
    recent_start = int(len(values) * (1 - RECENT_FRACTION))
    baseline_values = values[:baseline_end]
    recent_values = values[recent_start:]
    if not baseline_values or not recent_values:
        return None

    baseline = _median(baseline_values)
    scale = _noise_scale(baseline_values)
    recent = _median(recent_values)

    return SensorAssessment(
        machine_id=machine_id,
        sensor_type=sensor_type,
        baseline=baseline,
        recent=recent,
        scale=scale,
        shift_z=(recent - baseline) / scale,
        slope_per_hour=_slope_per_hour(moments, values),
        readings=len(values),
    )


def assess_machine(
    machine_id: str,
    machine_name: str,
    readings: list[dict],
    monitored: tuple[str, ...] = MONITORED_SENSORS,
) -> MachineHealth:
    """Assess every monitored sensor on one machine.

    `readings` are rows from GET /sensor-readings; `recorded_at` is used
    because it is when the hardware saw it, not when it reached us.
    """
    by_sensor: dict[str, list[tuple[datetime.datetime, float]]] = {}
    for row in readings:
        sensor_type = row["sensor_type"]
        if sensor_type not in monitored:
            continue
        moment = row["recorded_at"]
        if isinstance(moment, str):
            moment = datetime.datetime.fromisoformat(moment)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=datetime.timezone.utc)
        by_sensor.setdefault(sensor_type, []).append((moment, float(row["value"])))

    assessments = []
    for sensor_type, series in sorted(by_sensor.items()):
        assessment = assess_sensor(machine_id, sensor_type, series)
        if assessment is not None:
            assessments.append(assessment)

    return MachineHealth(
        machine_id=machine_id, machine_name=machine_name, assessments=assessments
    )
