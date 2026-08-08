"""Sensor reading ingest and queries.

`sensor_readings` is insert-only per the architecture rules, so there is
no PATCH or DELETE — a bad reading stays in the record and is dealt with
by whatever reads it.

**Why ingest is batch-native.** A single simulated site is three sensors
on each of a dozen machines, every tick. One HTTP request per reading
would be thousands of round trips to say very little, so POST takes a
list even when it holds one item. Real telemetry works the same way.

`recorded_at` comes from the device and is kept distinct from
`created_at`, which the database sets on write. A simulator replaying a
week of history in a minute makes the two differ by design.
"""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user
from app.features.machines.models import Machine
from app.features.sensors.models import SensorReading
from app.features.sensors.schemas import (
    MAX_CLOCK_SKEW,
    SensorReadingBatch,
    SensorReadingBatchResult,
    SensorReadingRead,
)
from app.features.users.models import User

router = APIRouter(prefix="/sensor-readings", tags=["sensors"])

# Readings accumulate without limit, so a query must never be able to ask
# for the whole table by accident.
DEFAULT_LIMIT = 500
MAX_LIMIT = 5000


@router.post("", response_model=SensorReadingBatchResult, status_code=201)
def ingest_sensor_readings(
    payload: SensorReadingBatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SensorReadingBatchResult:
    """Record a batch of readings.

    Open to any role: reporting what the hardware observed is the same
    kind of act as recording a sale, and a device has no way to be more
    privileged than the account it reports through.

    The batch is all-or-nothing. A partial success would leave the caller
    unable to tell which readings to resend.
    """
    # Resolve every distinct machine once rather than per reading — a
    # thousand readings from twelve machines is twelve lookups, not a
    # thousand.
    machine_ids = {reading.machine_id for reading in payload.readings}
    owned = {
        machine_id
        for (machine_id,) in db.query(Machine.id)
        .filter(Machine.id.in_(machine_ids), Machine.tenant_id == user.tenant_id)
        .all()
    }
    unknown = machine_ids - owned
    if unknown:
        raise HTTPException(
            status_code=404,
            detail=f"unknown machine in batch: {sorted(str(m) for m in unknown)[0]}",
        )

    ceiling = datetime.datetime.now(datetime.timezone.utc) + MAX_CLOCK_SKEW
    for reading in payload.readings:
        recorded_at = reading.recorded_at
        # A naive timestamp is assumed to be UTC; comparing it to an
        # aware one would raise instead of rejecting cleanly.
        if recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=datetime.timezone.utc)
        if recorded_at > ceiling:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="recorded_at is too far in the future",
            )

    db.add_all(
        [
            SensorReading(
                tenant_id=user.tenant_id,
                machine_id=reading.machine_id,
                sensor_type=reading.sensor_type,
                value=reading.value,
                recorded_at=reading.recorded_at,
            )
            for reading in payload.readings
        ]
    )
    db.commit()
    return SensorReadingBatchResult(created=len(payload.readings))


@router.get("", response_model=list[SensorReadingRead])
def list_sensor_readings(
    machine_id: uuid.UUID | None = None,
    sensor_type: str | None = None,
    since: datetime.datetime | None = Query(
        default=None, description="Only readings recorded at or after this time."
    ),
    until: datetime.datetime | None = Query(
        default=None, description="Only readings recorded strictly before this time."
    ),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SensorReading]:
    """Readings newest first, by the time they were recorded."""
    query = db.query(SensorReading).filter(SensorReading.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(SensorReading.machine_id == machine_id)
    if sensor_type is not None:
        query = query.filter(SensorReading.sensor_type == sensor_type)
    if since is not None:
        query = query.filter(SensorReading.recorded_at >= since)
    if until is not None:
        query = query.filter(SensorReading.recorded_at < until)
    return query.order_by(SensorReading.recorded_at.desc()).limit(limit).all()
