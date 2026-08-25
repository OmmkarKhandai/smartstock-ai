"""add transactions.unit_price

M12 step 2. A sale recorded what left the shelf and nothing about what
it was worth. `products.sale_price` (step 1) is the *current* price, and
a shop reprices things: multiplying last month's sales by today's price
would quietly rewrite what those sales were worth.

So the price is **copied onto the sale**, not looked up from it. The
column is a snapshot, deliberately not a foreign key.

**Nullable, and not backfilled.** Every transaction that already exists
was recorded before prices existed at all. Stamping them with the
catalogue's current price would invent takings nobody ever took, and
stamping them with 0.00 would say the goods were given away. NULL says
the only true thing: nobody recorded a price. The daily takings report
surfaces that rather than hiding it, refusing to total a day it cannot
total honestly.

The CHECK says a price belongs only to a sale. A restock's money is the
supplier's invoice, which lives on `batches.unit_cost`; an adjustment is
a correction to a count and has no customer price at all.

Revision ID: b7d2f4a91c60
Revises: a91c4d7e0b53
Create Date: 2026-08-25
"""

import sqlalchemy as sa
from alembic import op

revision = "b7d2f4a91c60"
down_revision = "a91c4d7e0b53"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(12, 2)


def upgrade() -> None:
    op.add_column("transactions", sa.Column("unit_price", MONEY, nullable=True))
    # 'SALE', not 'sale': SQLAlchemy's Enum stores member *names* in
    # Postgres, so raw SQL that says the value silently matches nothing.
    op.create_check_constraint(
        "ck_transaction_unit_price_is_sale_price",
        "transactions",
        "unit_price IS NULL OR (type = 'SALE' AND unit_price >= 0)",
    )


def downgrade() -> None:
    # Dropping the column takes its CHECK with it.
    op.drop_column("transactions", "unit_price")
