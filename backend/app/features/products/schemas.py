"""Pydantic schemas for the products feature."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import Price
from app.features.products.models import UnitOfMeasure


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1)
    name: str = Field(min_length=1)
    barcode: str | None = None
    # Defaulted, unlike the tenant's business type. Every product that
    # existed before this field was countable items, and EACH is what
    # they were — not a guess standing in for an unasked question.
    unit: UnitOfMeasure = UnitOfMeasure.EACH
    sold_loose: bool = False
    # Per `unit`: a loose product is priced per kilo, not per scoop.
    # Optional, because "not priced yet" is a real state and is not zero.
    sale_price: Price | None = None


class ProductUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=1)
    name: str | None = Field(default=None, min_length=1)
    barcode: str | None = None
    unit: UnitOfMeasure | None = None
    sold_loose: bool | None = None
    sale_price: Price | None = None


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    sku: str
    name: str
    barcode: str | None
    unit: UnitOfMeasure
    sold_loose: bool
    sale_price: Price | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
