"""add machines.tracking_mode

Whether stock leaving a location gets recorded by itself (a vending
machine registers every dispense) or relies on a person remembering (a
shop counter). The difference decides which locations get staleness
alerts and stock estimates, and it could not be read off the machine
type reliably enough to leave implicit — one shop can have both.

Existing machines are backfilled by the same rule new ones use: vending
machines and smart shelves report, everything else does not. That is not
a guess about unknown data — it is the honest reading of what each type
already was.

Revision ID: f6b3d80e5a92
Revises: e3f5a1c92b7d
Create Date: 2026-08-11
"""

import sqlalchemy as sa
from alembic import op

revision = "f6b3d80e5a92"
down_revision = "e3f5a1c92b7d"
branch_labels = None
depends_on = None

TRACKING_MODE = sa.Enum("REPORTED", "MANUAL", name="tracking_mode")


def upgrade() -> None:
    TRACKING_MODE.create(op.get_bind(), checkfirst=False)
    op.add_column(
        "machines", sa.Column("tracking_mode", TRACKING_MODE, nullable=True)
    )
    # The cast is required, not decoration. Postgres coerces a bare
    # literal ('MANUAL') into an enum happily, but a CASE expression has
    # type text, and text -> enum is not an implicit cast. Without
    # ::tracking_mode this fails with "column is of type tracking_mode
    # but expression is of type text".
    op.execute(
        "UPDATE machines SET tracking_mode = (CASE "
        "WHEN type IN ('VENDING_MACHINE', 'SMART_SHELF') THEN 'REPORTED' "
        "ELSE 'MANUAL' END)::tracking_mode"
    )
    op.alter_column("machines", "tracking_mode", nullable=False)


def downgrade() -> None:
    op.drop_column("machines", "tracking_mode")
    # drop_column leaves the enum type behind in Postgres; without this
    # the next upgrade fails on a type that already exists.
    TRACKING_MODE.drop(op.get_bind(), checkfirst=False)
