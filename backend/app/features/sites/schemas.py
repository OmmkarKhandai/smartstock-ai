"""Pydantic schemas for the sites feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SiteCreate(BaseModel):
    name: str
    address: str | None = None


class SiteUpdate(BaseModel):
    name: str | None = None
    address: str | None = None


class SiteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    address: str | None
    created_at: datetime
    updated_at: datetime
