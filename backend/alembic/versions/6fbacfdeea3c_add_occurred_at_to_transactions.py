"""add occurred_at to transactions

Revision ID: 6fbacfdeea3c
Revises: 888c3a61d7e9
Create Date: 2026-08-08 12:49:33.587899

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6fbacfdeea3c'
down_revision: Union[str, Sequence[str], None] = '888c3a61d7e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    Added in three steps rather than one. Autogenerate produced a single
    NOT NULL column with a `now()` default, which would have stamped
    every historical row with the moment of the migration — claiming
    that months of past sales all happened at deploy time.

    The only honest value for an existing row is its `created_at`: for
    rows written before this column existed, when the row arrived is the
    only record of when the event happened. So: add it nullable,
    backfill, then tighten.
    """
    op.add_column('transactions', sa.Column('occurred_at', sa.DateTime(), nullable=True))
    op.execute("UPDATE transactions SET occurred_at = created_at")
    op.alter_column(
        'transactions',
        'occurred_at',
        nullable=False,
        server_default=sa.text('now()'),
    )
    op.create_index(op.f('ix_transactions_occurred_at'), 'transactions', ['occurred_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_transactions_occurred_at'), table_name='transactions')
    op.drop_column('transactions', 'occurred_at')
