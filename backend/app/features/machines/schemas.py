"""Pydantic schemas for the machines feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.features.machines.models import MachineType, TrackingMode


class MachineCreate(BaseModel):
    site_id: uuid.UUID
    type: MachineType
    name: str
    config: dict = {}
    # Omit it and the server derives it from the type. Not required of
    # the caller, because most of the time the type already answers it
    # and asking would be a question with an obvious answer.
    tracking_mode: TrackingMode | None = None


class MachineUpdate(BaseModel):
    site_id: uuid.UUID | None = None
    type: MachineType | None = None
    name: str | None = None
    config: dict | None = None
    tracking_mode: TrackingMode | None = None


class MachineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    site_id: uuid.UUID
    type: MachineType
    name: str
    config: dict
    tracking_mode: TrackingMode
    created_at: datetime
    updated_at: datetime
