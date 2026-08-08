"""Pydantic schemas for the inventory feature."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.features.inventory.models import TransactionType


class TransactionCreate(BaseModel):
    """A signed change to stock at one position.

    `quantity` is a delta, not an absolute count, and its sign must
    match the transaction type:

      restock     +5   goods arriving
      sale        -3   goods leaving
      adjustment  ±n   a correction after a physical count

    Signed deltas are what make the ledger reconstructible: the sum of
    a position's transactions is its stock level. Recording a sale as
    +3 would be the single easiest way to corrupt that, so the sign is
    validated per type rather than inferred.
    """

    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    type: TransactionType
    quantity: int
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
    quantity: int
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
    quantity: int
    created_at: datetime.datetime
    updated_at: datetime.datetime


class StockMovementCreate(BaseModel):
    """Move a product from one storage position to another.

    There is no batch_id: which batches move is decided by the engine,
    earliest expiry first, so operators are not asked to pick lots by
    hand at a shelf.
    """

    from_position_id: uuid.UUID
    to_position_id: uuid.UUID
    product_id: uuid.UUID
    quantity: int = Field(gt=0, description="Always positive; direction is the two ids.")


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    from_position_id: uuid.UUID
    to_position_id: uuid.UUID
    product_id: uuid.UUID
    quantity: int
    moved_by: uuid.UUID | None
    created_at: datetime.datetime
