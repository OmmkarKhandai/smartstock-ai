"""Pydantic schemas for the machines feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.features.machines.models import MachineType


class MachineCreate(BaseModel):
    site_id: uuid.UUID
    type: MachineType
    name: str
    config: dict = {}


class MachineUpdate(BaseModel):
    site_id: uuid.UUID | None = None
    type: MachineType | None = None
    name: str | None = None
    config: dict | None = None


class MachineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    site_id: uuid.UUID
    type: MachineType
    name: str
    config: dict
    created_at: datetime
    updated_at: datetime
