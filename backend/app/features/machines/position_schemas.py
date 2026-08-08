"""Pydantic schemas for storage positions."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field


class StoragePositionCreate(BaseModel):
    machine_id: uuid.UUID
    code: str = Field(min_length=1)
    # None means a top-level position (a slot directly in the machine).
    parent_position_id: uuid.UUID | None = None


class StoragePositionUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1)
    parent_position_id: uuid.UUID | None = None


class StoragePositionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    parent_position_id: uuid.UUID | None
    code: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class StoragePositionNode(StoragePositionRead):
    """A position with its descendants nested inside it."""

    children: list["StoragePositionNode"] = []
