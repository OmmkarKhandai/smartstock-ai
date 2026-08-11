"""add products.sale_price, batches.unit_cost and tenants.currency

M12 step 1. The system tracked quantities and no money at all, so it
could say a shelf holds 40 kg of rice and not that the rice is worth
anything or that selling it made anything.

NUMERIC(12, 2), not float, for the reasons in ADR-003 — and money is the
worse case, because a day's takings is a few hundred additions and money
that does not add up destroys trust in everything else the app says.
Two places, not the three quantities use: a paisa is the smallest thing
anyone can pay.

**The prices are NULLABLE and are not backfilled.** Every product that
exists predates pricing, and inventing a price for it would put numbers
into a takings report that nobody ever entered. "Not priced yet" and
"free" are different facts; collapsing them into 0.00 makes the second
one unsayable and the first one invisible.

`tenants.currency` is NOT NULL and backfilled to INR. That is not the
same kind of guess: it names how to *print* an amount, every existing
tenant has no prices at all yet, and INR is changeable in one PATCH.

Revision ID: a91c4d7e0b53
Revises: 435df3401b04
Create Date: 2026-08-11
"""

import sqlalchemy as sa
from alembic import op

revision = "a91c4d7e0b53"
down_revision = "435df3401b04"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(12, 2)


def upgrade() -> None:
    op.add_column("products", sa.Column("sale_price", MONEY, nullable=True))
    op.create_check_constraint(
        "ck_product_sale_price_non_negative",
        "products",
        "sale_price IS NULL OR sale_price >= 0",
    )

    op.add_column("batches", sa.Column("unit_cost", MONEY, nullable=True))
    op.create_check_constraint(
        "ck_batch_unit_cost_non_negative",
        "batches",
        "unit_cost IS NULL OR unit_cost >= 0",
    )

    # Add nullable, backfill, then tighten — the same shape M6 needed for
    # transactions.occurred_at. Adding it NOT NULL in one step fails the
    # moment any tenant already exists, which they do.
    op.add_column("tenants", sa.Column("currency", sa.String(3), nullable=True))
    op.execute("UPDATE tenants SET currency = 'INR' WHERE currency IS NULL")
    op.alter_column("tenants", "currency", nullable=False)


def downgrade() -> None:
    op.drop_column("tenants", "currency")
    # Dropping the column drops its CHECK with it, so the constraints
    # need no separate drop.
    op.drop_column("batches", "unit_cost")
    op.drop_column("products", "sale_price")
