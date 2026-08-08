"""Turning a forecast into something a person can act on.

A predicted number is not useful on its own. What a stock controller
wants is "VM-02 runs out of cola in about five hours" — so this walks
the forecast forward, subtracting predicted demand from stock on hand
until it reaches zero, and reports the hours until that happens.

Severity comes from how soon, not how much: a machine emptying in two
hours is urgent whether it is short by 5 units or 50.

Alerts are not re-raised while an equivalent one is still open. A job
running hourly would otherwise produce a wall of identical warnings,
which is how alert lists get ignored. That check lives here rather than
in the API because how often to re-warn is this job's policy.
"""

import datetime
from dataclasses import dataclass

ALERT_TYPE = "low_stock_forecast"
MAINTENANCE_ALERT_TYPE = "sensor_drift"

# Hours-to-stockout at or under which each severity applies.
CRITICAL_HOURS = 4.0
WARNING_HOURS = 12.0


@dataclass
class StockoutProjection:
    machine_id: str
    product_id: str
    machine_name: str
    product_sku: str
    units_on_hand: float
    hours_until_empty: float | None  # None means "not within the horizon"
    horizon_hours: int

    @property
    def severity(self) -> str | None:
        if self.hours_until_empty is None:
            return None
        if self.hours_until_empty <= CRITICAL_HOURS:
            return "critical"
        if self.hours_until_empty <= WARNING_HOURS:
            return "warning"
        return "info"

    def message(self) -> str:
        hours = self.hours_until_empty
        if hours is None:
            return (
                f"{self.machine_name} has enough {self.product_sku} for the "
                f"next {self.horizon_hours} hours"
            )
        when = "under an hour" if hours < 1 else f"about {hours:.0f} hours"
        return (
            f"{self.machine_name} is forecast to run out of {self.product_sku} "
            f"in {when} ({self.units_on_hand:.0f} on hand)"
        )


def project_stockout(
    *,
    machine_id: str,
    product_id: str,
    machine_name: str,
    product_sku: str,
    units_on_hand: float,
    forecast: list[float],
    start: datetime.datetime,
    bucket_hours: float = 1.0,
) -> StockoutProjection:
    """Walk the forecast forward until stock would hit zero.

    Interpolates within the bucket that empties, so a machine holding 3
    units against a forecast of 6 an hour reports half an hour rather
    than a whole one.
    """
    remaining = units_on_hand
    hours_until_empty: float | None = None

    for index, predicted in enumerate(forecast):
        if predicted <= 0:
            continue
        if remaining - predicted <= 0:
            fraction = remaining / predicted if predicted else 0.0
            hours_until_empty = (index + fraction) * bucket_hours
            break
        remaining -= predicted

    return StockoutProjection(
        machine_id=machine_id,
        product_id=product_id,
        machine_name=machine_name,
        product_sku=product_sku,
        units_on_hand=units_on_hand,
        hours_until_empty=hours_until_empty,
        horizon_hours=int(len(forecast) * bucket_hours),
    )


def alerts_to_raise(
    projections: list[StockoutProjection],
    open_alerts: list[dict],
    *,
    include_info: bool = False,
) -> list[dict]:
    """Which projections deserve a new alert right now.

    `open_alerts` is what `GET /alerts?status=open&alert_type=...`
    returned. A machine already carrying an open low-stock alert is
    skipped, so re-running the job does not pile up duplicates.
    """
    already_open = {
        alert["machine_id"]
        for alert in open_alerts
        if alert.get("alert_type") == ALERT_TYPE and alert.get("machine_id")
    }

    wanted = []
    for projection in projections:
        severity = projection.severity
        if severity is None:
            continue
        if severity == "info" and not include_info:
            continue
        if projection.machine_id in already_open:
            continue
        wanted.append(
            {
                "alert_type": ALERT_TYPE,
                "severity": severity,
                "message": projection.message(),
                "machine_id": projection.machine_id,
            }
        )
    return wanted


def maintenance_alerts_to_raise(
    health_reports: list, open_alerts: list[dict]
) -> list[dict]:
    """Which degrading machines deserve a new maintenance alert.

    Same de-duplication rule as low stock: a machine already carrying an
    open drift alert is skipped. A sensor that keeps drifting would
    otherwise raise a fresh alert on every run, and the one that mattered
    would be lost in the pile.
    """
    already_open = {
        alert["machine_id"]
        for alert in open_alerts
        if alert.get("alert_type") == MAINTENANCE_ALERT_TYPE and alert.get("machine_id")
    }

    wanted = []
    for health in health_reports:
        if health.severity is None or health.machine_id in already_open:
            continue
        wanted.append(
            {
                "alert_type": MAINTENANCE_ALERT_TYPE,
                "severity": health.severity,
                "message": health.message(),
                "machine_id": health.machine_id,
            }
        )
    return wanted
