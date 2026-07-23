"""Reusable column mixins shared by every ORM model.

Every table in the schema needs a UUID primary key and a created_at
timestamp; most also need tenant_id and updated_at. Defining these once
avoids repeating identical columns across 12 model files.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class UUIDPrimaryKeyMixin:
    """Adds a UUID `id` primary key, generated client-side."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class CreatedAtMixin:
    """Adds `created_at` only — for insert-only (immutable) tables."""

    created_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )


class TimestampMixin(CreatedAtMixin):
    """Adds `created_at` and `updated_at` — for mutable tables."""

    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TenantScopedMixin:
    """Adds a required, indexed `tenant_id` foreign key.

    Every table except `tenants` itself is scoped this way to enforce
    strict multi-tenant isolation (see CLAUDE.md architecture rules).
    """

    @declared_attr
    def tenant_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False, index=True
        )
