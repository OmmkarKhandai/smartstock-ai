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
import enum
import uuid

from sqlalchemy import Boolean, Date, Enum, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class UnitOfMeasure(str, enum.Enum):
    """What a quantity of this product counts.

    Without this, `quantity: 2` is ambiguous — two cans, or two
    kilograms of rice? Every existing product predates the question and
    is EACH, which is what they all were.
    """

    EACH = "each"
    KG = "kg"
    G = "g"
    LITRE = "litre"
    ML = "ml"


class Product(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("tenant_id", "barcode"),
        UniqueConstraint("tenant_id", "sku"),
    )

    sku: Mapped[str] = mapped_column(nullable=False)
    barcode: Mapped[str | None] = mapped_column(nullable=True)
    name: Mapped[str] = mapped_column(nullable=False)
    unit: Mapped[UnitOfMeasure] = mapped_column(
        Enum(UnitOfMeasure, name="unit_of_measure"),
        nullable=False,
        default=UnitOfMeasure.EACH,
    )
    # Not the same question as `unit`, though they usually agree. `unit`
    # says what the number means; this says whether stock leaves in
    # amounts nobody counts exactly — rice scooped from a sack, oil
    # ladled from a tin. A sealed 1 kg packet is unit=EACH and not
    # loose; that same rice sold from the sack is unit=KG and loose.
    #
    # The distinction earns its place because loose goods are precisely
    # the ones a shopkeeper forgets to record, which is what the rest of
    # this milestone is about.
    sold_loose: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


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
