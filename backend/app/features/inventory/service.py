"""The inventory engine.

Everything that actually changes a stock level lives here, so the two
routers on top of it cannot drift apart on the rules.

The design rests on one invariant: **a position's stock level is the sum
of its transactions.** `transactions` is insert-only, so it is the record
of truth; `stock.quantity` is a running total kept alongside it because
recomputing every level from the full history on each read would not
survive a real warehouse.

That is why transaction quantities are signed deltas rather than
positive numbers with a separate direction — a sum only reconstructs
the level if the signs are already right.
"""

import decimal
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.quantity import ZERO, format_quantity
from app.features.inventory.models import Stock, TransactionType
from app.features.machines.models import Machine, StoragePosition
from app.features.products.models import Batch, Product

# Which sign each transaction type is allowed to carry. Enforcing this
# is what stops a sale being recorded as +3 and quietly inflating stock.
_SIGN_RULES: dict[TransactionType, str] = {
    TransactionType.RESTOCK: "positive",
    TransactionType.SALE: "negative",
    TransactionType.ADJUSTMENT: "non-zero",
}


def assert_quantity_sign(
    transaction_type: TransactionType, quantity: decimal.Decimal
) -> None:
    rule = _SIGN_RULES[transaction_type]
    ok = {
        "positive": quantity > ZERO,
        "negative": quantity < ZERO,
        "non-zero": quantity != ZERO,
    }[rule]
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"a {transaction_type.value} must have a {rule} quantity "
                f"(got {format_quantity(quantity)})"
            ),
        )


def resolve_position(
    db: Session, tenant_id: uuid.UUID, position_id: uuid.UUID
) -> StoragePosition:
    position = (
        db.query(StoragePosition)
        .filter(
            StoragePosition.id == position_id,
            StoragePosition.tenant_id == tenant_id,
        )
        .first()
    )
    if position is None:
        raise HTTPException(status_code=404, detail="storage position not found")
    return position


def resolve_machine(db: Session, tenant_id: uuid.UUID, machine_id: uuid.UUID) -> Machine:
    machine = (
        db.query(Machine)
        .filter(Machine.id == machine_id, Machine.tenant_id == tenant_id)
        .first()
    )
    if machine is None:
        raise HTTPException(status_code=404, detail="machine not found")
    return machine


def resolve_product(db: Session, tenant_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.tenant_id == tenant_id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")
    return product


def resolve_location(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    machine_id: uuid.UUID,
    position_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID | None,
) -> StoragePosition:
    """Check every id belongs to this tenant and that they agree.

    Foreign keys guarantee each id exists; none of them can express
    "and it belongs to the caller's tenant", nor that the position sits
    on the named machine, nor that the batch is a batch *of that
    product*. Those are the mismatches this catches.
    """
    resolve_machine(db, tenant_id, machine_id)

    position = resolve_position(db, tenant_id, position_id)
    if position.machine_id != machine_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="storage position belongs to a different machine",
        )

    resolve_product(db, tenant_id, product_id)

    if batch_id is not None:
        batch = (
            db.query(Batch)
            .filter(Batch.id == batch_id, Batch.tenant_id == tenant_id)
            .first()
        )
        if batch is None:
            raise HTTPException(status_code=404, detail="batch not found")
        if batch.product_id != product_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="batch belongs to a different product",
            )

    return position


def _find_stock_row(
    db: Session,
    tenant_id: uuid.UUID,
    machine_id: uuid.UUID,
    position_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID | None,
    *,
    lock: bool,
) -> Stock | None:
    query = db.query(Stock).filter(
        Stock.tenant_id == tenant_id,
        Stock.machine_id == machine_id,
        Stock.storage_position_id == position_id,
        Stock.product_id == product_id,
        # `== None` renders as IS NULL, which `is None` would not.
        Stock.batch_id == batch_id,
    )
    if lock:
        # Serialises concurrent changes to this row. Two simultaneous
        # sales would otherwise both read 10, both write 9, and one sale
        # would vanish — the classic lost update.
        query = query.with_for_update()
    return query.first()


def get_or_create_stock_row(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    machine_id: uuid.UUID,
    position_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID | None,
) -> Stock:
    """Fetch the stock row for this exact location, creating it at zero.

    Two requests can reach the insert together; the unique constraint
    lets exactly one win. The loser catches the IntegrityError and reads
    the row the winner made. The insert runs inside a SAVEPOINT so that
    failure discards only the insert, not the caller's whole transaction.
    """
    row = _find_stock_row(
        db, tenant_id, machine_id, position_id, product_id, batch_id, lock=True
    )
    if row is not None:
        return row

    row = Stock(
        tenant_id=tenant_id,
        machine_id=machine_id,
        storage_position_id=position_id,
        product_id=product_id,
        batch_id=batch_id,
        quantity=ZERO,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        row = _find_stock_row(
            db, tenant_id, machine_id, position_id, product_id, batch_id, lock=True
        )
        if row is None:  # pragma: no cover - only if the constraint changed
            raise
    return row


def recorded_units_at(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    position_id: uuid.UUID,
    product_id: uuid.UUID,
) -> decimal.Decimal:
    """What the ledger says is at a position, summed across batches.

    Both a stock check and a stock estimate compare themselves against
    this number, and both were computing it inline. One definition
    matters more than the duplication saved: if the two ever disagreed
    about what "the recorded level" means, a discrepancy alert and an
    estimate would quietly be measuring against different baselines.

    Batches are summed away on purpose — a person counting a shelf, or a
    camera looking at one, sees units, not lots.
    """
    return sum(
        (
            row.quantity
            for row in db.query(Stock).filter(
                Stock.tenant_id == tenant_id,
                Stock.storage_position_id == position_id,
                Stock.product_id == product_id,
            )
        ),
        ZERO,
    )


def apply_delta(stock: Stock, delta: decimal.Decimal) -> Stock:
    """Move a stock level by `delta`, refusing to go below zero."""
    new_quantity = stock.quantity + delta
    if new_quantity < ZERO:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"insufficient stock: {format_quantity(stock.quantity)} available, "
                f"{format_quantity(abs(delta))} requested"
            ),
        )
    stock.quantity = new_quantity
    return stock


def rows_in_fefo_order(
    db: Session,
    tenant_id: uuid.UUID,
    position_id: uuid.UUID,
    product_id: uuid.UUID,
) -> list[Stock]:
    """Stock at a position, earliest-expiring batch first.

    FEFO — first expiry, first out — is what keeps perishable goods from
    ageing out on a shelf while newer deliveries are picked instead.

    An outer join keeps rows whose batch_id is null (stock with no batch
    tracking); they sort last, because an unknown expiry is not an
    urgent one and consuming them first would leave dated goods to rot.
    """
    return (
        db.query(Stock)
        .outerjoin(Batch, Stock.batch_id == Batch.id)
        .filter(
            Stock.tenant_id == tenant_id,
            Stock.storage_position_id == position_id,
            Stock.product_id == product_id,
            Stock.quantity > ZERO,
        )
        .order_by(
            Batch.expiry_date.asc().nullslast(),
            Batch.received_at.asc().nullslast(),
            Stock.created_at,
        )
        .with_for_update(of=Stock)
        .all()
    )
