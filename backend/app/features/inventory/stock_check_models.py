"""Stock verification records.

A stock check is somebody — or something — counting what is physically
at a position and comparing it with what the system believes.

**On the computer vision in this milestone.** The project's plan is
YOLOv8 counting units from a camera frame. There are no cameras and no
images here, and there is no honest way to fake a trained detector. So
what exists is the half that does not depend on one: the record of a
count, the comparison against expected stock, and the alert when they
disagree. `source` says where the number came from, and a real detector
becomes a new source rather than a rewrite.

A check never changes stock. A camera that miscounts through a
reflection must not be able to silently rewrite inventory; it raises a
discrepancy, and a human decides whether to record the adjustment. That
is also why this table is insert-only — the count is what was seen, and
disagreeing with it later is a new observation, not an edit.
"""

import datetime
import enum
import uuid

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Integer, Numeric
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin


class StockCheckSource(str, enum.Enum):
    VISION = "vision"          # a camera and a detector
    MANUAL = "manual"          # a person counting
    WEIGHT = "weight"          # inferred from a shelf's load cell


class StockCheck(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "stock_checks"
    __table_args__ = (
        CheckConstraint("counted_units >= 0", name="ck_stock_check_counted_non_negative"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_stock_check_confidence_range",
        ),
    )

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    storage_position_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("storage_positions.id"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id"), nullable=False, index=True
    )
    source: Mapped[StockCheckSource] = mapped_column(
        Enum(StockCheckSource, name="stock_check_source"), nullable=False
    )
    counted_units: Mapped[int] = mapped_column(Integer, nullable=False)
    # What the system believed at the moment of the check. Stored rather
    # than recomputed, because stock moves and a check is only meaningful
    # against the number it was actually compared with.
    expected_units: Mapped[int] = mapped_column(Integer, nullable=False)
    # A detector's own certainty. Null for a human count — a person does
    # not report a probability.
    confidence: Mapped[float | None] = mapped_column(Numeric, nullable=True)
    checked_at: Mapped[datetime.datetime] = mapped_column(nullable=False, index=True)

    @property
    def discrepancy(self) -> int:
        """Counted minus expected. Negative means stock is missing."""
        return self.counted_units - self.expected_units
