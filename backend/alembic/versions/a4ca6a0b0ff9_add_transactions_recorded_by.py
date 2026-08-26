"""add transactions.recorded_by

Revision ID: a4ca6a0b0ff9
Revises: b7d2f4a91c60
Create Date: 2026-08-26 12:29:22.050921

Nullable and deliberately not backfilled.  Every transaction written
from here on carries the authenticated user behind it, but rows written
before this column existed have no such record, and stamping them with
the tenant's first admin would invent a fact about who was standing at
the counter.  NULL says the only true thing: nobody recorded it.

Autogenerate emitted `create_foreign_key(None, ...)` and the matching
`drop_constraint(None, ...)`.  Postgres would have picked a name on the
way up, but the downgrade had nothing to drop and would have failed on
the first rollback.  Both are named explicitly below, following the
`<table>_<column>_fkey` pattern every other constraint in this schema
already uses -- which is also exactly what Postgres would have chosen.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4ca6a0b0ff9'
down_revision: Union[str, Sequence[str], None] = 'b7d2f4a91c60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_NAME = "transactions_recorded_by_fkey"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('transactions', sa.Column('recorded_by', sa.UUID(), nullable=True))
    op.create_index(
        op.f('ix_transactions_recorded_by'), 'transactions', ['recorded_by'], unique=False
    )
    op.create_foreign_key(FK_NAME, 'transactions', 'users', ['recorded_by'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(FK_NAME, 'transactions', type_='foreignkey')
    op.drop_index(op.f('ix_transactions_recorded_by'), table_name='transactions')
    op.drop_column('transactions', 'recorded_by')
