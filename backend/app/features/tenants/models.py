"""Tenant model — the root of multi-tenant isolation.

Every other table is scoped to a tenant_id that references this table.
Tenants themselves have no tenant_id (there is nothing above them).
"""

import enum

from sqlalchemy import Enum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TimestampMixin, UUIDPrimaryKeyMixin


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
