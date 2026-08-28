"""Tenant model — the root of multi-tenant isolation.

Every other table is scoped to a tenant_id that references this table.
Tenants themselves have no tenant_id (there is nothing above them).
"""

import enum

from sqlalchemy import Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.core.money import DEFAULT_CURRENCY
from app.core.timezones import DEFAULT_TIMEZONE, MAX_TIMEZONE_LENGTH


class BusinessType(str, enum.Enum):
    """What a tenant actually operates.

    Asked once at signup, because it decides what the rest of the app
    should offer. A kirana shop and a vending operator both track stock,
    but "add a machine" is the wrong words for one of them and the right
    words for the other.

    This is deliberately about the *business*, not the individual
    location: a tenant answers this once, then adds as many machines,
    shops or godowns as it likes. Those carry their own `machines.type`.

    OTHER exists so the list never has to be complete before someone can
    sign up, and so tenants created before this question existed have an
    honest value rather than a guessed one.
    """

    VENDING_OPERATOR = "vending_operator"
    KIRANA_STORE = "kirana_store"
    RETAIL_CHAIN = "retail_chain"
    PHARMACY = "pharmacy"
    RESTAURANT = "restaurant"
    WAREHOUSE_OPERATOR = "warehouse_operator"
    OTHER = "other"


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(nullable=False)
    business_type: Mapped[BusinessType] = mapped_column(
        Enum(BusinessType, name="business_type"), nullable=False
    )
    # ISO 4217, one per tenant. This says how to *print* an amount and
    # nothing else — nothing in the system converts between currencies,
    # and nothing should until there is a rates source and a decision
    # about which day's rate a historical sale is worth.
    #
    # A plain 3-char code rather than an enum: adding a currency should
    # not need a migration, and there is no behaviour attached to which
    # one it is.
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default=DEFAULT_CURRENCY
    )

    # Which day a sale belongs to (M15 step 2). An IANA name — the
    # "Asia/Kolkata" kind, not a "+05:30" offset — because an offset is
    # wrong twice a year anywhere that observes daylight saving, and a
    # takings report that silently shifts by an hour each spring is
    # worse than one that is honestly in UTC.
    #
    # Defaults to UTC, which is exactly what the report did before this
    # column existed. That is the point: every tenant keeps the behaviour
    # it already had until someone deliberately sets their own zone, so
    # this change cannot move a number under anyone's feet.
    timezone: Mapped[str] = mapped_column(
        String(MAX_TIMEZONE_LENGTH), nullable=False, default=DEFAULT_TIMEZONE
    )
