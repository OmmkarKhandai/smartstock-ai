"""Tenant model — the root of multi-tenant isolation.

Every other table is scoped to a tenant_id that references this table.
Tenants themselves have no tenant_id (there is nothing above them).
"""

from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(nullable=False)
