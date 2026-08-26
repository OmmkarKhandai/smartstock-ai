"""Pydantic schemas for the inventory feature."""

import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import Money, Price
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
    # Captured by the server from the product when a sale is recorded;
    # callers never supply it.  NULL means the product had not been
    # priced yet, not that the sale was free.
    unit_price: Price | None
    occurred_at: datetime.datetime
    created_at: datetime.datetime
    # Who recorded it.  NULL on rows written before the ledger tracked
    # this, which is not the same as nobody having served them.
    recorded_by: uuid.UUID | None = None
    # The name to print beside the row, resolved server-side because
    # GET /users is admin/manager only and the person reading the sale
    # screen is usually STAFF — they could see an id and never a name.
    # Falls back to the email when a user has no full_name recorded.
    # Read straight off Transaction.recorded_by_name, which is a plain
    # property on the model rather than a column.
    recorded_by_name: str | None = None


class DailyTakingsRead(BaseModel):
    """One UTC calendar day's sales report.

    `takings` is NULL if even one sale lacks a captured price.  A partial
    total would look complete but silently omit money, whereas zero is a
    real price and contributes normally.  `unpriced_*` tells the caller
    exactly why a day is incomplete.
    """

    date: datetime.date
    currency: str
    sale_count: int
    units_sold: Quantity
    takings: Money | None
    unpriced_sales: int
    unpriced_units: Quantity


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


class StockEstimateCreate(BaseModel):
    """What the estimator thinks is really at a position.

    `recorded_units` is not accepted from the caller — the server reads
    the ledger itself. A job that could supply both sides of the
    comparison could make them agree.
    """

    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    estimated_units: Quantity = Field(ge=0)
    lower_units: Quantity = Field(ge=0)
    upper_units: Quantity = Field(ge=0)
    based_on_check_id: uuid.UUID | None = None
    hours_since_basis: float = Field(ge=0)
    method: str = Field(min_length=1, max_length=40)
    estimated_at: datetime.datetime | None = None


class StockEstimateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    machine_id: uuid.UUID
    storage_position_id: uuid.UUID
    product_id: uuid.UUID
    estimated_units: Quantity
    lower_units: Quantity
    upper_units: Quantity
    recorded_units: Quantity
    based_on_check_id: uuid.UUID | None
    hours_since_basis: float
    method: str
    estimated_at: datetime.datetime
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
