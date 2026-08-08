"""add stock uniqueness and non-negative quantity constraints

Revision ID: 888c3a61d7e9
Revises: a2e4c708186a
Create Date: 2026-08-08 08:58:18.466083

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '888c3a61d7e9'
down_revision: Union[str, Sequence[str], None] = 'a2e4c708186a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        'uq_stock_position_product_batch',
        'stock',
        ['tenant_id', 'machine_id', 'storage_position_id', 'product_id', 'batch_id'],
        postgresql_nulls_not_distinct=True,
    )
    # Added by hand: Alembic's autogenerate does not detect CHECK
    # constraints, so this one would silently never reach the database.
    op.create_check_constraint(
        'ck_stock_quantity_non_negative', 'stock', 'quantity >= 0'
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_stock_quantity_non_negative', 'stock', type_='check')
    op.drop_constraint('uq_stock_position_product_batch', 'stock', type_='unique')
