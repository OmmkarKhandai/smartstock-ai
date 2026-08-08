"""Pydantic schemas for batches.

Kept in their own module rather than schemas.py so the product
catalogue and the batch/expiry concern stay readable side by side.
"""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field


class BatchCreate(BaseModel):
    product_id: uuid.UUID
    batch_code: str = Field(min_length=1)
    expiry_date: datetime.date | None = None
    manufactured_at: datetime.date | None = None


class BatchUpdate(BaseModel):
    batch_code: str | None = Field(default=None, min_length=1)
    expiry_date: datetime.date | None = None
    manufactured_at: datetime.date | None = None


class BatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    product_id: uuid.UUID
    batch_code: str
    expiry_date: datetime.date | None
    manufactured_at: datetime.date | None
    received_at: datetime.datetime
    created_at: datetime.datetime
    updated_at: datetime.datetime
