"""Product and Batch models.

Product: `sku` is the tenant's internal code, `barcode` is a nullable
EAN/UPC. Both are unique per tenant (barcode explicitly required by
the architecture rules; sku follows the same logic since it must be
unambiguous within a tenant).

Batch: expiry/lot data, referenced by `stock.batch_id` (ADR-002).
Suppliers and purchase_orders are deferred to M8, so batches have no
supplier link yet.
"""

import datetime
import uuid

from sqlalchemy import Date, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class Product(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("tenant_id", "barcode"),
        UniqueConstraint("tenant_id", "sku"),
    )

    sku: Mapped[str] = mapped_column(nullable=False)
    barcode: Mapped[str | None] = mapped_column(nullable=True)
    name: Mapped[str] = mapped_column(nullable=False)


class Batch(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "batches"

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    batch_code: Mapped[str] = mapped_column(nullable=False)
    expiry_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    manufactured_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    received_at: Mapped[datetime.datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )
