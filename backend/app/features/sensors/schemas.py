"""Pydantic schemas for sensor readings."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

# One request carries many readings (see the router docstring). Capped so
# a single call cannot ask the server to hold an unbounded list in memory.
MAX_BATCH_SIZE = 1000

# How far ahead of the server a device's clock may be. Sensor timestamps
# come from the device, and clocks disagree — the same lesson as JWT iat
# in core/security.py. Beyond this the reading is not skew, it is wrong.
MAX_CLOCK_SKEW = datetime.timedelta(minutes=5)


class SensorReadingIn(BaseModel):
    machine_id: uuid.UUID
    sensor_type: str = Field(min_length=1, max_length=64)
    value: float
    recorded_at: datetime.datetime


class SensorReadingBatch(BaseModel):
    readings: list[SensorReadingIn] = Field(min_length=1, max_length=MAX_BATCH_SIZE)


class SensorReadingBatchResult(BaseModel):
    """Ingest acknowledgement.

    Deliberately not the created rows: a device posting a thousand
    readings does not need a thousand echoed back.
    """

    created: int


class SensorReadingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    sensor_type: str
    value: float
    recorded_at: datetime.datetime
    created_at: datetime.datetime
