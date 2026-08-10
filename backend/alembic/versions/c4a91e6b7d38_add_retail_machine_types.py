"""add store_section, counter and cold_storage to machine_type

A kirana shop keeps stock on an aisle, behind the counter and in a
fridge. Before this it had to call all three a "vending machine", a
"smart shelf" or a "warehouse", which made the data a lie.

The enum is REBUILT rather than extended. `ALTER TYPE ... ADD VALUE` is
the shorter route, but Postgres cannot remove a value again, so that
migration would have no honest downgrade. Rename-create-cast-drop is
reversible, which is what lets upgrade -> downgrade -> upgrade be
tested — the sequence that caught the orphaned enum type in M8.

Downgrade REFUSES rather than guesses. If a machine is a counter, there
is no old value that means counter; mapping it to WAREHOUSE would
silently relabel a shop's till as a godown and nothing downstream could
tell it had happened. The operator is told what to fix instead.

Revision ID: c4a91e6b7d38
Revises: b1c7f4e29a05
Create Date: 2026-08-11
"""

import sqlalchemy as sa
from alembic import op

revision = "c4a91e6b7d38"
down_revision = "b1c7f4e29a05"
branch_labels = None
depends_on = None

# SQLAlchemy's Enum stores member NAMES in Postgres, not values, so
# these are upper case and the data holds 'STORE_SECTION'.
OLD_VALUES = ("VENDING_MACHINE", "SMART_SHELF", "WAREHOUSE")
ADDED_VALUES = ("STORE_SECTION", "COUNTER", "COLD_STORAGE")
NEW_VALUES = OLD_VALUES + ADDED_VALUES


def _rebuild(values: tuple[str, ...]) -> None:
    """Swap machine_type for a type with a different value list."""
    op.execute("ALTER TYPE machine_type RENAME TO machine_type_old")
    sa.Enum(*values, name="machine_type").create(op.get_bind(), checkfirst=False)
    op.execute(
        "ALTER TABLE machines ALTER COLUMN type "
        "TYPE machine_type USING type::text::machine_type"
    )
    op.execute("DROP TYPE machine_type_old")


def upgrade() -> None:
    _rebuild(NEW_VALUES)


def downgrade() -> None:
    in_use = ", ".join(f"'{value}'" for value in ADDED_VALUES)
    stranded = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM machines WHERE type::text IN ({in_use})"))
        .scalar()
    )
    if stranded:
        raise RuntimeError(
            f"{stranded} machine(s) use a type this downgrade removes "
            f"({', '.join(ADDED_VALUES)}). Re-type or delete them first — "
            "picking a replacement here would silently mislabel real stock."
        )
    _rebuild(OLD_VALUES)
