"""Pydantic schemas for the tenants feature."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import CURRENCY_PATTERN
from app.features.tenants.models import BusinessType


class TenantUpdate(BaseModel):
    name: str | None = None
    currency: str | None = Field(default=None, pattern=CURRENCY_PATTERN)
    # Changeable: a shop that starts as one thing and grows into another
    # should not have to abandon its data to say so. Admin-only, like
    # the name, because it changes what the app offers everyone else.
    business_type: BusinessType | None = None


class TenantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    business_type: BusinessType
    currency: str
    created_at: datetime
    updated_at: datetime
