"""Machine and StoragePosition models.

Machine: a single `machines` table with a `type` enum and a `config`
JSONB column for type-specific settings — never separate tables per
machine type (ADR-001).

StoragePosition: arbitrary-depth nesting via a nullable, self-referencing
`parent_position_id`, so the same table models a flat vending-machine
slot, a shelf section, or a deeply nested warehouse bin (ADR-002).
"""

import enum
import uuid

from sqlalchemy import Enum, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class MachineType(str, enum.Enum):
    VENDING_MACHINE = "vending_machine"
    SMART_SHELF = "smart_shelf"
    WAREHOUSE = "warehouse"


class Machine(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "machines"

    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sites.id"), nullable=False, index=True
    )
    type: Mapped[MachineType] = mapped_column(
        Enum(MachineType, name="machine_type"), nullable=False
    )
    name: Mapped[str] = mapped_column(nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class StoragePosition(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "storage_positions"

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    parent_position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("storage_positions.id"),
        nullable=True,
        index=True,
    )
    code: Mapped[str] = mapped_column(nullable=False)
