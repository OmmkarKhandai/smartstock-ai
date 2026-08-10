"""decimal quantities, plus products.unit and products.sold_loose

Stock quantities were INTEGER, which said a stock level is always a
whole number. True of cans in a vending machine, false of rice in a
kirana shop. They become NUMERIC(12, 3).

NUMERIC, not DOUBLE PRECISION. Postgres numeric is exact decimal
arithmetic; float8 cannot represent 0.1, so a few hundred loose sales
would drift a stock level away from the sum of its own transactions and
quietly break the M4 invariant. The same reason the application uses
Decimal rather than float.

Widening integer -> numeric is safe and lossless in both directions
*as long as nothing fractional has been written yet*, which is why the
downgrade checks rather than truncates. Silently turning 1.5 kg of dal
into 1 or 2 kg would corrupt a real stock level to satisfy a rollback.

products.unit is backfilled to EACH and products.sold_loose to false.
That is not a guess standing in for an unasked question: every product
created before this migration was a countable item, because nothing
else could be represented.

Revision ID: d7e2b8f04c16
Revises: c4a91e6b7d38
Create Date: 2026-08-11
"""

import sqlalchemy as sa
from alembic import op

revision = "d7e2b8f04c16"
down_revision = "c4a91e6b7d38"
branch_labels = None
depends_on = None

# table, column
QUANTITY_COLUMNS = [
    ("stock", "quantity"),
    ("transactions", "quantity"),
    ("stock_movements", "quantity"),
    ("unmet_demand", "units"),
]

UNIT_OF_MEASURE = sa.Enum("EACH", "KG", "G", "LITRE", "ML", name="unit_of_measure")


def upgrade() -> None:
    for table, column in QUANTITY_COLUMNS:
        op.alter_column(
            table,
            column,
            type_=sa.Numeric(12, 3),
            existing_type=sa.Integer(),
            existing_nullable=False,
            postgresql_using=f"{column}::numeric(12,3)",
        )

    UNIT_OF_MEASURE.create(op.get_bind(), checkfirst=False)
    op.add_column("products", sa.Column("unit", UNIT_OF_MEASURE, nullable=True))
    op.add_column(
        "products",
        sa.Column(
            "sold_loose", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.execute("UPDATE products SET unit = 'EACH' WHERE unit IS NULL")
    op.alter_column("products", "unit", nullable=False)


def downgrade() -> None:
    bind = op.get_bind()

    fractional = []
    for table, column in QUANTITY_COLUMNS:
        count = bind.execute(
            sa.text(f"SELECT count(*) FROM {table} WHERE {column} <> trunc({column})")
        ).scalar()
        if count:
            fractional.append(f"{table}.{column}: {count} row(s)")
    if fractional:
        raise RuntimeError(
            "cannot narrow quantities back to integers — fractional values "
            "exist and rounding them would corrupt real stock levels. "
            + "; ".join(fractional)
        )

    op.drop_column("products", "sold_loose")
    op.drop_column("products", "unit")
    # drop_column does NOT drop the enum type in Postgres; without this
    # the next upgrade fails on a type that already exists.
    UNIT_OF_MEASURE.drop(bind, checkfirst=False)

    for table, column in QUANTITY_COLUMNS:
        op.alter_column(
            table,
            column,
            type_=sa.Integer(),
            existing_type=sa.Numeric(12, 3),
            existing_nullable=False,
            postgresql_using=f"{column}::integer",
        )
