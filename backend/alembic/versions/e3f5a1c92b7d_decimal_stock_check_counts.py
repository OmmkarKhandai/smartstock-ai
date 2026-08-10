"""make stock_checks counts decimal

ADR-003 converted stock, transactions, stock_movements and unmet_demand
but left stock_checks integer, which meant a shop could *sell* 1.5 kg of
rice and then not be able to *count* it. Counting is where a manual
shop's real stock level comes from, so the gap mattered more than the
original scope suggested.

`discrepancy` needs no migration — it is a Python property over the two
columns, not stored.

Revision ID: e3f5a1c92b7d
Revises: d7e2b8f04c16
Create Date: 2026-08-11
"""

import sqlalchemy as sa
from alembic import op

revision = "e3f5a1c92b7d"
down_revision = "d7e2b8f04c16"
branch_labels = None
depends_on = None

COLUMNS = ("counted_units", "expected_units")


def upgrade() -> None:
    for column in COLUMNS:
        op.alter_column(
            "stock_checks",
            column,
            type_=sa.Numeric(12, 3),
            existing_type=sa.Integer(),
            existing_nullable=False,
            postgresql_using=f"{column}::numeric(12,3)",
        )


def downgrade() -> None:
    bind = op.get_bind()
    stranded = bind.execute(
        sa.text(
            "SELECT count(*) FROM stock_checks WHERE "
            "counted_units <> trunc(counted_units) "
            "OR expected_units <> trunc(expected_units)"
        )
    ).scalar()
    if stranded:
        raise RuntimeError(
            f"{stranded} stock check(s) hold fractional counts. Rounding a "
            "recorded count to satisfy a rollback would falsify an "
            "observation — delete or correct them first."
        )

    for column in COLUMNS:
        op.alter_column(
            "stock_checks",
            column,
            type_=sa.Integer(),
            existing_type=sa.Numeric(12, 3),
            existing_nullable=False,
            postgresql_using=f"{column}::integer",
        )
