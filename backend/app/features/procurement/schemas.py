"""Pydantic schemas for procurement."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.features.procurement.models import PurchaseOrderStatus


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1)
    contact_email: EmailStr | None = None
    lead_time_days: int = Field(default=7, ge=0, le=365)


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    contact_email: EmailStr | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    is_active: bool | None = None


class SupplierRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    contact_email: EmailStr | None
    lead_time_days: int
    is_active: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime


class PurchaseOrderLineCreate(BaseModel):
    product_id: uuid.UUID
    quantity_ordered: int = Field(gt=0)


class PurchaseOrderLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    quantity_ordered: int
    quantity_received: int


class PurchaseOrderCreate(BaseModel):
    supplier_id: uuid.UUID
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1)
    destination_position_id: uuid.UUID | None = None
    reference: str | None = None
    expected_at: datetime.date | None = None


class PurchaseOrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    supplier_id: uuid.UUID
    destination_position_id: uuid.UUID | None
    status: PurchaseOrderStatus
    reference: str | None
    expected_at: datetime.date | None
    placed_at: datetime.datetime | None
    received_at: datetime.datetime | None
    lines: list[PurchaseOrderLineRead]
    created_at: datetime.datetime
    updated_at: datetime.datetime


class ReceiptLine(BaseModel):
    product_id: uuid.UUID
    quantity_received: int = Field(ge=0)


class ReceiveRequest(BaseModel):
    """What actually turned up.

    Omit `lines` and the whole order is treated as arriving in full;
    supply them to record a short or partial delivery. `batch_id` is
    optional but worth giving, since goods arriving with an expiry date
    are what makes FEFO work later.
    """

    destination_position_id: uuid.UUID | None = None
    lines: list[ReceiptLine] | None = None
    batch_id: uuid.UUID | None = None
