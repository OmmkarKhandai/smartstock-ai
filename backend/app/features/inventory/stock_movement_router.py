"""Moving stock between storage positions.

A movement is goods walking from one position to another — receiving to
storage, storage to a picking face, the backroom to a shelf. Nothing is
created or destroyed, so the two sides always net to zero.

**Why the engine picks the batches.** `stock_movements` has no
batch_id, so a movement row cannot say which lot travelled. Rather than
make the caller name a batch the record cannot keep, the engine
consumes **first expiry, first out**: the soonest-to-expire goods leave
first. That is the behaviour a warehouse actually wants, and it is why
batches carry an expiry date at all.

Batch identity is preserved on arrival — six units of LOT-A landing at
the shelf become six units of LOT-A there, not six anonymous units — so
expiry tracking survives the trip even though the movement row itself
cannot describe it.
"""

import datetime
import decimal
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.quantity import ZERO, format_quantity
from app.features.auth.dependencies import get_current_user
from app.features.inventory.models import Stock, StockMovement
from app.features.inventory.schemas import StockMovementCreate, StockMovementRead
from app.features.inventory.service import (
    apply_delta,
    get_or_create_stock_row,
    resolve_position,
    rows_in_fefo_order,
)
from app.features.machines.models import StoragePosition
from app.features.products.models import Product
from app.features.users.models import User

router = APIRouter(prefix="/stock-movements", tags=["inventory"])


@router.post("", response_model=StockMovementRead, status_code=201)
def create_stock_movement(
    payload: StockMovementCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StockMovement:
    """Move `quantity` of a product from one position to another.

    Open to STAFF: physically shifting goods between positions is
    ordinary floor work, and unlike an adjustment it cannot change how
    much stock exists in total.
    """
    if payload.from_position_id == payload.to_position_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="source and destination positions are the same",
        )

    source = resolve_position(db, user.tenant_id, payload.from_position_id)
    destination = resolve_position(db, user.tenant_id, payload.to_position_id)

    product = (
        db.query(Product)
        .filter(Product.id == payload.product_id, Product.tenant_id == user.tenant_id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")

    available_rows = rows_in_fefo_order(
        db, user.tenant_id, source.id, payload.product_id
    )
    available = sum((row.quantity for row in available_rows), ZERO)
    if available < payload.quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"insufficient stock: {format_quantity(available)} available at "
                f"the source position, {format_quantity(payload.quantity)} requested"
            ),
        )

    _transfer(
        db,
        user,
        source_rows=available_rows,
        destination=destination,
        quantity=payload.quantity,
        product_id=payload.product_id,
    )

    movement = StockMovement(
        tenant_id=user.tenant_id,
        from_position_id=source.id,
        to_position_id=destination.id,
        product_id=payload.product_id,
        quantity=payload.quantity,
        moved_by=user.id,
        occurred_at=payload.occurred_at
        or datetime.datetime.now(datetime.timezone.utc),
    )
    db.add(movement)
    db.commit()
    db.refresh(movement)
    return movement


def _transfer(
    db: Session,
    user: User,
    *,
    source_rows: list[Stock],
    destination: StoragePosition,
    quantity: decimal.Decimal,
    product_id: uuid.UUID,
) -> None:
    """Take `quantity` from the source rows in order, adding it opposite.

    Walks the already-FEFO-ordered rows, draining each before touching
    the next, so a move of 8 across batches of 6 and 4 takes all 6 of
    the earliest and 2 of the next. The same walk moves 2.5 kg across
    sacks of 1.75 and 3.
    """
    remaining = quantity
    for row in source_rows:
        if remaining == ZERO:
            break
        taken = min(row.quantity, remaining)
        apply_delta(row, -taken)
        remaining -= taken

        # Same batch on arrival, so expiry tracking survives the move.
        arriving = get_or_create_stock_row(
            db,
            user.tenant_id,
            machine_id=destination.machine_id,
            position_id=destination.id,
            product_id=product_id,
            batch_id=row.batch_id,
        )
        apply_delta(arriving, taken)


@router.get("", response_model=list[StockMovementRead])
def list_stock_movements(
    product_id: uuid.UUID | None = None,
    from_position_id: uuid.UUID | None = None,
    to_position_id: uuid.UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StockMovement]:
    query = db.query(StockMovement).filter(StockMovement.tenant_id == user.tenant_id)
    if product_id is not None:
        query = query.filter(StockMovement.product_id == product_id)
    if from_position_id is not None:
        query = query.filter(StockMovement.from_position_id == from_position_id)
    if to_position_id is not None:
        query = query.filter(StockMovement.to_position_id == to_position_id)
    return query.order_by(StockMovement.occurred_at.desc()).all()
