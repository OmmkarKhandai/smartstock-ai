"""Pydantic schemas for the inventory feature."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.core.quantity import Quantity
from app.features.inventory.models import TransactionType
from app.features.inventory.stock_check_models import StockCheckSource


class TransactionCreate(BaseModel):
    """A signed change to stock at one position.

    `quantity` is a delta, not an absolute count, and its sign must
    match the transaction type:

      restock     +5     goods arriving
      sale        -3     goods leaving
      sale        -1.5   1.5 kg of dal leaving
      adjustment  ±n     a correction after a physical count

    Signed deltas are what make the ledger reconstructible: the sum of
    a position's transactions is its stock level. Recording a sale as
    +3 would be the single easiest way to corrupt that, so the sign is
    validated per type rather than inferred.

    Quantities are decimal to three places, because loose goods do not
    come in whole numbers. Whether that makes sense for a given product
    is the product's `unit` — three tenths of a can does not.
    """

    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    type: TransactionType
    quantity: Quantity
    batch_id: uuid.UUID | None = None
    # When it actually happened. Omit it and the server uses now, which
    # is right for a machine reporting live. A machine that was offline
    # sends the real moment, so demand history stays truthful.
    occurred_at: datetime.datetime | None = None


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    storage_position_id: uuid.UUID | None
    product_id: uuid.UUID
    batch_id: uuid.UUID | None
    type: TransactionType
    quantity: Quantity
    occurred_at: datetime.datetime
    created_at: datetime.datetime


class StockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID | None
    quantity: Quantity
    created_at: datetime.datetime
    updated_at: datetime.datetime


class UnmetDemandCreate(BaseModel):
    """Demand that arrived with nothing to serve it.

    Reported by whatever noticed — a vending machine that registered a
    selection it could not dispense, or an operator turning someone away.
    """

    machine_id: uuid.UUID
    product_id: uuid.UUID
    units: Quantity = Field(gt=0)
    storage_position_id: uuid.UUID | None = None
    occurred_at: datetime.datetime | None = None


class UnmetDemandRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    storage_position_id: uuid.UUID | None
    product_id: uuid.UUID
    units: Quantity
    occurred_at: datetime.datetime
    created_at: datetime.datetime


class StockMovementCreate(BaseModel):
    """Move a product from one storage position to another.

    There is no batch_id: which batches move is decided by the engine,
    earliest expiry first, so operators are not asked to pick lots by
    hand at a shelf.
    """

    from_position_id: uuid.UUID
    to_position_id: uuid.UUID
    product_id: uuid.UUID
    quantity: Quantity = Field(
        gt=0, description="Always positive; direction is the two ids."
    )
    occurred_at: datetime.datetime | None = None


class StockCheckCreate(BaseModel):
    """A count of what is physically at a position."""

    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    source: StockCheckSource
    counted_units: Quantity = Field(ge=0)
    # A detector's certainty. Left out by a human, who does not report
    # a probability.
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    checked_at: datetime.datetime | None = None


class StockCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    source: StockCheckSource
    counted_units: Quantity
    expected_units: Quantity
    discrepancy: Quantity
    confidence: float | None
    checked_at: datetime.datetime
    created_at: datetime.datetime


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    from_position_id: uuid.UUID
    to_position_id: uuid.UUID
    product_id: uuid.UUID
    quantity: Quantity
    moved_by: uuid.UUID | None
    occurred_at: datetime.datetime
    created_at: datetime.datetime
