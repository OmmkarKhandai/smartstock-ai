"""Supplier and purchase order models.

Deferred to M8 by the architecture rules, and this is M8.

`purchase_order_lines` is a separate table rather than a JSON column on
the order, because a purchase order has a *variable number* of lines —
the same rule that keeps storage_positions and stock out of `machines`.

Receiving is not a status flag alone. Goods actually arriving means
stock arriving, so it writes restock transactions through the same
engine everything else uses. There is no second path into stock levels.
"""

import datetime
import enum
import uuid

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class PurchaseOrderStatus(str, enum.Enum):
    DRAFT = "draft"
    PLACED = "placed"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class Supplier(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    name: Mapped[str] = mapped_column(nullable=False)
    contact_email: Mapped[str | None] = mapped_column(nullable=True)
    # Used to judge whether an order will arrive before stock runs out.
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)


class PurchaseOrder(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "purchase_orders"

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False, index=True
    )
    # Where the goods should land when they arrive. Nullable so a draft
    # can be written before anyone has decided.
    destination_position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("storage_positions.id"), nullable=True, index=True
    )
    status: Mapped[PurchaseOrderStatus] = mapped_column(
        Enum(PurchaseOrderStatus, name="purchase_order_status"),
        nullable=False,
        default=PurchaseOrderStatus.DRAFT,
    )
    reference: Mapped[str | None] = mapped_column(nullable=True)
    expected_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    placed_at: Mapped[datetime.datetime | None] = mapped_column(nullable=True)
    received_at: Mapped[datetime.datetime | None] = mapped_column(nullable=True)

    # The first ORM relationship in the project — everything else joins
    # by foreign key in the router. An order and its lines are a single
    # aggregate: you never want one without the other, and listing
    # orders without it would be a query per order. `selectin` fetches
    # all lines for a page in one extra statement.
    lines: Mapped[list["PurchaseOrderLine"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PurchaseOrderLine.created_at",
    )


class PurchaseOrderLine(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        # One line per product per order; a second line for the same
        # product is an edit to the first, not a new row.
        UniqueConstraint("purchase_order_id", "product_id"),
        CheckConstraint("quantity_ordered > 0", name="ck_po_line_quantity_positive"),
        CheckConstraint(
            "quantity_received >= 0", name="ck_po_line_received_non_negative"
        ),
    )

    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    quantity_ordered: Mapped[int] = mapped_column(Integer, nullable=False)
    # Tracked separately because a supplier can short-ship, and the
    # difference is the thing worth knowing.
    quantity_received: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="lines")
