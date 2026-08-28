"""add tenants.timezone

M15 step 2. Takings were UTC calendar days, which for a shop in India
cuts the day at 05:30 local — the last two hours of Monday's trade
landed on Tuesday, and no total ever matched the till.

An IANA name ("Asia/Kolkata"), never an offset. An offset is a fact about
one instant, not a place: anywhere observing daylight saving changes
offset twice a year, so a report pinned to one would slide by an hour
each spring and produce two days that overlap.

**Backfilled to UTC, not to a guess.** UTC is exactly what the report
already did, so every existing tenant keeps the numbers it has already
seen until someone deliberately sets their own zone. Backfilling to
'Asia/Kolkata' would have been the more useful default for this
project's likely users and would also have silently restated every
historical day's takings, which is not a migration's decision to make.

Added nullable, backfilled, then tightened — the same three steps
`tenants.currency` needed in M12 and `transactions.occurred_at` in M6.
Adding it NOT NULL in one step fails the moment any tenant already
exists, which they do.

Revision ID: dfe21ac23240
Revises: 217f2b8114de
Create Date: 2026-08-28 12:54:00.338938

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dfe21ac23240'
down_revision: Union[str, Sequence[str], None] = '217f2b8114de'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("tenants", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.execute("UPDATE tenants SET timezone = 'UTC' WHERE timezone IS NULL")
    op.alter_column("tenants", "timezone", nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("tenants", "timezone")
