"""SensorReading model.

Insert-only per the architecture rules — sensor data is never
corrected in place. `sensor_type` is a free-text string (not an enum)
because it varies by machine and simulator config, not by fixed schema.
`recorded_at` is when the reading occurred; `created_at` is when it
was written to the database — a simulator may backfill readings, so
the two can differ.
"""

import datetime
import uuid

from sqlalchemy import ForeignKey, Numeric
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin


class SensorReading(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "sensor_readings"

    machine_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("machines.id"), nullable=False, index=True
    )
    sensor_type: Mapped[str] = mapped_column(nullable=False)
    value: Mapped[float] = mapped_column(Numeric, nullable=False)
    recorded_at: Mapped[datetime.datetime] = mapped_column(nullable=False)
