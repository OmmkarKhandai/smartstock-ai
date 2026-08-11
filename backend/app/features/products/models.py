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
import decimal
import enum
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    ForeignKey,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.core.money import DECIMAL_PLACES, MAX_DIGITS

# See app/core/money.py. Two decimal places, not the three quantities
# use: a paisa is the smallest thing anyone can pay.
MONEY = Numeric(MAX_DIGITS, DECIMAL_PLACES)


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
        CheckConstraint(
            "sale_price IS NULL OR sale_price >= 0",
            name="ck_product_sale_price_non_negative",
        ),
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
    # What it currently sells for, per `unit` — so a loose product's
    # price is per kilo, not per scoop.
    #
    # Nullable, and it stays nullable: a shop can be running the app for
    # stock control before it has priced anything, and every product that
    # existed before this column has no price. "Not priced yet" and
    # "free" are different facts and must not collapse into 0.
    #
    # This is the CURRENT price, not the price history. What a past sale
    # was worth lives on the transaction — see M12 step 2.
    sale_price: Mapped[decimal.Decimal | None] = mapped_column(
        MONEY, nullable=True
    )


class Batch(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint(
            "unit_cost IS NULL OR unit_cost >= 0",
            name="ck_batch_unit_cost_non_negative",
        ),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    batch_code: Mapped[str] = mapped_column(nullable=False)
    # What this delivery cost, per unit of the product.
    #
    # On the batch and not the product, because a batch *is* a delivery
    # and a delivery has a price on its invoice. The same rice costs
    # differently in different weeks, and averaging that away would make
    # margin a fiction. FEFO already decides which batch left, so the
    # cost of a sale is the cost of the batch it actually named.
    unit_cost: Mapped[decimal.Decimal | None] = mapped_column(
        MONEY, nullable=True
    )
    expiry_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    manufactured_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    received_at: Mapped[datetime.datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )
