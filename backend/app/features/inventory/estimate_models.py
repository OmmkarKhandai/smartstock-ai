"""What we think is actually on the shelf, as against what we recorded.

See ADR-004 for why this is its own table rather than a stock check or a
transaction. The short version: `stock_checks` holds things somebody
observed, `transactions` holds things that happened, and an estimate is
neither — it is an opinion about what happened while nobody was writing.

Insert-only, like every other observation and prediction in this system.
An estimate that turns out wrong is not edited; the next run makes a new
one, and the old one stays so it can be scored against whatever was
eventually counted.

**Nothing here is authoritative.** No reorder, no purchase order and no
stock level is derived from these rows. The one thing an estimate is
allowed to do is tell a person that counting a shelf is worth their
time.
"""

import datetime
import decimal
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.mixins import CreatedAtMixin, TenantScopedMixin, UUIDPrimaryKeyMixin
from app.features.inventory.models import QUANTITY


class StockEstimate(UUIDPrimaryKeyMixin, TenantScopedMixin, CreatedAtMixin, Base):
    __tablename__ = "stock_estimates"
    __table_args__ = (
        # An interval that does not contain its own estimate is a bug in
        # whatever produced it, and one that would be easy to miss.
        CheckConstraint(
            "lower_units <= estimated_units AND estimated_units <= upper_units",
            name="ck_stock_estimate_interval_contains_estimate",
        ),
        CheckConstraint(
            "lower_units >= 0", name="ck_stock_estimate_lower_non_negative"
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

    estimated_units: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)
    # An interval, not a point. "Probably 8 to 14 kg, last counted three
    # days ago" is honest; "11.3 kg" is a fiction with decimals, and a
    # shopkeeper who acts on the decimals once and finds them wrong will
    # never trust the number again.
    lower_units: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)
    upper_units: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)

    # What the ledger claimed at the same moment. Stored rather than
    # recomputed for the same reason stock_checks stores expected_units:
    # the comparison is only meaningful against the number it was
    # actually made against.
    recorded_units: Mapped[decimal.Decimal] = mapped_column(QUANTITY, nullable=False)

    # The count this was extrapolated from. Nullable because a location
    # may never have been counted, in which case the estimate starts from
    # the ledger and says so.
    based_on_check_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stock_checks.id"), nullable=True, index=True
    )
    # Trading hours since that starting point — the thing the estimate
    # actually extrapolates over, and why the interval widens.
    hours_since_basis: Mapped[float] = mapped_column(nullable=False)
    # Which method produced it, so a later comparison can tell them
    # apart rather than treating all past estimates as one model.
    method: Mapped[str] = mapped_column(String(40), nullable=False)

    estimated_at: Mapped[datetime.datetime] = mapped_column(nullable=False, index=True)
