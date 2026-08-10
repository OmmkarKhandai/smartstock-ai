"""Stock, Transaction, and StockMovement models.

Stock: current quantity of a product (optionally a specific batch) at
a storage position. Mutable — it's the live snapshot, updated as
transactions and movements occur.

Transaction: an insert-only record of stock changing at a machine
(sale, restock, adjustment). Immutable per the architecture rules —
no updated_at, corrections are new rows, never edits.

StockMovement: an insert-only record of stock moving between two
storage positions (receiving -> storage -> picking -> outbound), per
ADR-002. `moved_by` is nullable to allow automated/simulator-driven
moves that have no human operator.
"""

import datetime
import decimal
import enum
import uuid

from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import CreatedAtMixin, TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.core.quantity import DECIMAL_PLACES, MAX_DIGITS

# Numeric, not Integer: a shop sells 1.5 kg of dal. Numeric is exact
# decimal arithmetic in Postgres — unlike float8, which cannot hold 0.1
# and would let a stock level drift away from the sum of its own
# transactions. See app/core/quantity.py.
QUANTITY = Numeric(MAX_DIGITS, DECIMAL_PLACES)


class TransactionType(str, enum.Enum):
    SALE = "sale"
    RESTOCK = "restock"
    ADJUSTMENT = "adjustment"


class Stock(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "stock"
    __table_args__ = (
        # One row per product-and-batch per position. Without this, two
        # concurrent restocks both find "no existing row" and each insert
        # one, silently splitting a level of 20 into 12 and 8 — a bug that
        # only shows under load and cannot be reconstructed afterwards.
        #
        # nulls_not_distinct matters because batch_id is nullable and
        # Postgres normally treats every NULL as unique, which would let
        # untracked-batch stock duplicate freely. Needs Postgres 15+.
        UniqueConstraint(
            "tenant_id",
            "machine_id",
            "storage_position_id",
            "product_id",
            "batch_id",
            name="uq_stock_position_product_batch",
            postgresql_nulls_not_distinct=True,
        ),
        # Stock is a physical count; there is no such thing as -3 cans on
        # a shelf. The engine checks before every decrement, and this is
        # the backstop if a future code path forgets to.
        CheckConstraint("quantity >= 0", name="ck_stock_quantity_non_negative"),
    )

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    storage_position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("storage_positions.id"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("batches.id"), nullable=True, index=True
    )
    quantity: Mapped[decimal.Decimal] = mapped_column(
        QUANTITY, nullable=False, default=decimal.Decimal(0)
    )


class Transaction(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "transactions"

    # When the sale or restock actually happened, as against created_at,
    # which is when the row reached the database. The two differ whenever
    # a machine reports late — an offline vending machine syncing an
    # hour of sales would otherwise stamp all of them at the sync, and
    # any demand forecast built on that history would be wrong.
    #
    # sensor_readings has carried this distinction (recorded_at) since
    # M2; transactions did not, which only became visible when M6 tried
    # to build a time series and found a simulated day of sales bunched
    # into eight seconds of wall clock.
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        nullable=False, server_default=func.now(), index=True
    )

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    storage_position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("storage_positions.id"),
        nullable=True,
        index=True,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("batches.id"), nullable=True, index=True
    )
    type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, name="transaction_type"), nullable=False
    )
    quantity: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)


class StockMovement(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "stock_movements"

    # When the goods actually moved, as against created_at, which is when
    # the row was written. M6 gave this to transactions and deliberately
    # skipped movements; the inconsistency was not worth keeping once a
    # simulated restocking run needed to sit in the right hour.
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        nullable=False, server_default=func.now(), index=True
    )

    from_position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("storage_positions.id"),
        nullable=False,
        index=True,
    )
    to_position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("storage_positions.id"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    quantity: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)
    moved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True
    )


class UnmetDemand(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    """Demand that arrived and could not be served.

    The reason this table exists: `transactions` records *sales*, and a
    customer who found an empty slot leaves no row. So the sales history
    is censored — it is the minimum of true demand and what stock
    allowed — and a model fitted on it under-forecasts exactly the
    machines that run dry most, which are the ones most in need of a good
    forecast.

    Recording the miss makes the history honest. It is a separate table
    rather than a transaction type on purpose: a lost sale moves no
    stock, and putting it in the ledger would break the invariant that a
    position's stock level is the sum of its transactions.

    Insert-only, like every other observation.
    """

    __tablename__ = "unmet_demand"
    __table_args__ = (
        CheckConstraint("units > 0", name="ck_unmet_demand_units_positive"),
    )

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    storage_position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("storage_positions.id"), nullable=True, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    units: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        nullable=False, server_default=func.now(), index=True
    )
