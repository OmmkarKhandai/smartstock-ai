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
    """A place stock sits, inside a site.

    "Machine" is the historical name and stays as the table and route
    name, but the list is not machines-only: a kirana shop's stock sits
    on an aisle, behind a counter and in a fridge, and calling those
    machines in the *database* is harmless while calling them that in
    the *interface* is not. Which of these a tenant is offered follows
    from tenants.business_type — see the frontend's business profiles.

    Adding to this list is exactly what ADR-001 is for: one table, one
    type enum, no new tables per kind.
    """

    VENDING_MACHINE = "vending_machine"
    SMART_SHELF = "smart_shelf"
    WAREHOUSE = "warehouse"
    STORE_SECTION = "store_section"
    COUNTER = "counter"
    COLD_STORAGE = "cold_storage"


class TrackingMode(str, enum.Enum):
    """Whether stock leaving here gets recorded by itself.

    REPORTED — something posts every event without being asked. A vending
    machine registers each dispense; the simulator does the same through
    the API. What the ledger says is what happened.

    MANUAL — a person records it, and will forget. A shopkeeper serves
    forty customers in an hour and writes down the big ones. The ledger
    drifts *above* reality, and the drift is invisible: nothing is
    missing from the data, the data is just incomplete.

    This is stored per location and not derived from `type`, because one
    shop can have both — a smart fridge that reports and a counter that
    does not. It is defaulted from the tenant's business type at
    creation, which is a starting guess, not a rule.

    Only MANUAL locations get staleness alerts and stock estimates. A
    REPORTED location that goes quiet is a broken device, which is M7's
    job, not this one's.
    """

    REPORTED = "reported"
    MANUAL = "manual"


# The kinds that report by construction: a dispense is an electrical
# event the machine already knows about. Everything else — an aisle, a
# counter, a fridge, a godown — empties when a person takes something
# off it, and is recorded only if that person says so.
_SELF_REPORTING_TYPES = frozenset(
    {MachineType.VENDING_MACHINE, MachineType.SMART_SHELF}
)


def default_tracking_mode(machine_type: MachineType) -> TrackingMode:
    """The starting guess for a new location.

    Taken from the machine type rather than the tenant's business type,
    which is a deliberate narrowing of the original plan. Business type
    is the weaker signal: a vending operator's godown is still restocked
    by hand, and a kirana shop that installs a vending machine gets a
    location that genuinely does report itself. The type says which of
    those this is; the business type only says which is more likely.

    It is a default, not a rule — the column is editable precisely
    because the guess will sometimes be wrong.
    """
    return (
        TrackingMode.REPORTED
        if machine_type in _SELF_REPORTING_TYPES
        else TrackingMode.MANUAL
    )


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
    tracking_mode: Mapped[TrackingMode] = mapped_column(
        Enum(TrackingMode, name="tracking_mode"),
        nullable=False,
        default=TrackingMode.REPORTED,
    )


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
