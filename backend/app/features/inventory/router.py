"""Stock levels and the transaction ledger.

Two endpoints matter here:

- `GET /stock` reads current levels.
- `POST /transactions` is the only way a level changes. It writes an
  immutable ledger row and moves the running total in the same database
  transaction, so the two can never disagree.

There is no PATCH or DELETE on a transaction. The architecture rules
make `transactions` insert-only: a mistake is corrected by recording an
adjustment, never by editing history. That is what makes the ledger
worth trusting.

A transaction names one exact stock row — machine, position, product and
batch (or no batch). It does not pick batches for you, because
`transactions.batch_id` exists precisely so the record says which batch
moved. Movements are the opposite case: `stock_movements` has no
batch_id, so the engine chooses there. See stock_movement_router.
"""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user
from app.features.inventory.models import (
    Stock,
    Transaction,
    TransactionType,
    UnmetDemand,
)
from app.features.inventory.schemas import (
    StockRead,
    TransactionCreate,
    TransactionRead,
    UnmetDemandCreate,
    UnmetDemandRead,
)
from app.features.inventory.service import (
    apply_delta,
    assert_quantity_sign,
    get_or_create_stock_row,
    resolve_location,
    resolve_machine,
    resolve_product,
)
from app.features.users.models import User, UserRole

router = APIRouter(tags=["inventory"])

# The ledger only grows, so reads are bounded. Same reasoning as
# sensor_readings, and the same numbers, for consistency.
DEFAULT_LIMIT = 500
MAX_LIMIT = 5000

# How far ahead of the server a reporting machine's clock may be, matching
# the allowance sensor readings make.
MAX_CLOCK_SKEW = datetime.timedelta(minutes=5)


@router.get("/stock", response_model=list[StockRead])
def list_stock(
    machine_id: uuid.UUID | None = None,
    storage_position_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    include_empty: bool = Query(
        default=False,
        description="Include rows sitting at zero. Off by default: a "
        "position that has been emptied keeps its row forever.",
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Stock]:
    query = db.query(Stock).filter(Stock.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(Stock.machine_id == machine_id)
    if storage_position_id is not None:
        query = query.filter(Stock.storage_position_id == storage_position_id)
    if product_id is not None:
        query = query.filter(Stock.product_id == product_id)
    if not include_empty:
        query = query.filter(Stock.quantity > 0)
    return query.order_by(Stock.created_at).all()


@router.post("/transactions", response_model=TransactionRead, status_code=201)
def create_transaction(
    payload: TransactionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Transaction:
    """Record a stock change and apply it to the running level.

    Open to STAFF for sales and restocks: recording what physically
    happened at a machine is exactly their job. Adjustments are the
    exception — see the role check below.
    """
    assert_quantity_sign(payload.type, payload.quantity)

    if payload.occurred_at is not None:
        occurred_at = payload.occurred_at
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=datetime.timezone.utc)
        ceiling = datetime.datetime.now(datetime.timezone.utc) + MAX_CLOCK_SKEW
        if occurred_at > ceiling:
            # Same allowance sensor readings make for a device clock.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="occurred_at is too far in the future",
            )

    # An adjustment rewrites a count to whatever the operator says, so
    # it can paper over shrinkage. Sales and restocks describe events;
    # adjustments overrule them, and that needs a manager.
    if payload.type is TransactionType.ADJUSTMENT and user.role not in (
        UserRole.ADMIN,
        UserRole.MANAGER,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin or manager may record an adjustment",
        )

    resolve_location(
        db,
        user.tenant_id,
        machine_id=payload.machine_id,
        position_id=payload.storage_position_id,
        product_id=payload.product_id,
        batch_id=payload.batch_id,
    )

    stock = get_or_create_stock_row(
        db,
        user.tenant_id,
        machine_id=payload.machine_id,
        position_id=payload.storage_position_id,
        product_id=payload.product_id,
        batch_id=payload.batch_id,
    )
    apply_delta(stock, payload.quantity)

    # Copy the catalogue price onto the sale instead of pointing at it.
    # A shop reprices; a report that multiplied last month's sales by
    # this month's price would rewrite what those sales were worth.
    #
    # An unpriced product yields an unpriced sale, and that NULL is left
    # alone rather than becoming 0.00. The takings report refuses to
    # total a day containing one, which is the point: a partial cash
    # total looks trustworthy while silently omitting money.
    unit_price = None
    if payload.type is TransactionType.SALE:
        unit_price = resolve_product(db, user.tenant_id, payload.product_id).sale_price

    transaction = Transaction(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        storage_position_id=payload.storage_position_id,
        product_id=payload.product_id,
        batch_id=payload.batch_id,
        type=payload.type,
        quantity=payload.quantity,
        unit_price=unit_price,
        # Stamped from the token, never from the payload. Letting a
        # caller name the author of a ledger row would make the field
        # worth less than nothing: an insert-only record that anyone can
        # sign with somebody else's name is worse than no record of who
        # served, because it looks like evidence.
        recorded_by=user.id,
        # Omitted means "happening now"; the column's server default
        # would do the same, but being explicit keeps the returned row
        # populated without a second round trip.
        occurred_at=payload.occurred_at or datetime.datetime.now(datetime.timezone.utc),
    )
    db.add(transaction)
    # One commit for the ledger row and the level together — a crash
    # between them would leave stock disagreeing with its own history.
    db.commit()
    db.refresh(transaction)
    return transaction


@router.post("/unmet-demand", response_model=UnmetDemandRead, status_code=201)
def record_unmet_demand(
    payload: UnmetDemandCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UnmetDemand:
    """Record demand that arrived with nothing to serve it.

    This is the row that stops the sales history being a lie by omission.
    Sales alone are censored — a customer who found an empty slot leaves
    no trace — so a forecast fitted on them under-predicts precisely the
    machines that keep running dry.

    Open to any role, and to machines: noticing a selection that could
    not be dispensed is the same kind of observation as recording a sale.
    """
    if payload.storage_position_id is not None:
        resolve_location(
            db,
            user.tenant_id,
            machine_id=payload.machine_id,
            position_id=payload.storage_position_id,
            product_id=payload.product_id,
            batch_id=None,
        )
    else:
        # The position is optional — a machine may know only that it
        # could not serve a product, not which slot was empty.
        resolve_machine(db, user.tenant_id, payload.machine_id)
        resolve_product(db, user.tenant_id, payload.product_id)

    event = UnmetDemand(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        storage_position_id=payload.storage_position_id,
        product_id=payload.product_id,
        units=payload.units,
        occurred_at=payload.occurred_at
        or datetime.datetime.now(datetime.timezone.utc),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


@router.get("/unmet-demand", response_model=list[UnmetDemandRead])
def list_unmet_demand(
    machine_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    since: datetime.datetime | None = None,
    until: datetime.datetime | None = None,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[UnmetDemand]:
    query = db.query(UnmetDemand).filter(UnmetDemand.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(UnmetDemand.machine_id == machine_id)
    if product_id is not None:
        query = query.filter(UnmetDemand.product_id == product_id)
    if since is not None:
        query = query.filter(UnmetDemand.occurred_at >= since)
    if until is not None:
        query = query.filter(UnmetDemand.occurred_at < until)
    return query.order_by(UnmetDemand.occurred_at.desc()).limit(limit).all()


@router.get("/transactions", response_model=list[TransactionRead])
def list_transactions(
    machine_id: uuid.UUID | None = None,
    storage_position_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    type: TransactionType | None = None,
    recorded_by: uuid.UUID | None = Query(
        default=None, description="Only transactions recorded by this user."
    ),
    since: datetime.datetime | None = Query(
        default=None, description="Only transactions that occurred at or after this time."
    ),
    until: datetime.datetime | None = Query(
        default=None, description="Only transactions that occurred strictly before this time."
    ),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Transaction]:
    """The ledger, most recent event first.

    The window and limit exist because the ledger only ever grows. This
    endpoint used to return every row a tenant had, which was fine at a
    few hundred and would not have been at a few million — and M6's
    forecasting reads history in windows anyway.

    Ordering and filtering are on `occurred_at`, not `created_at`. When a
    machine reports late those differ, and "what sold on Tuesday" is a
    question about when it sold, not when the row was written.
    """
    query = db.query(Transaction).filter(Transaction.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(Transaction.machine_id == machine_id)
    if storage_position_id is not None:
        query = query.filter(Transaction.storage_position_id == storage_position_id)
    if product_id is not None:
        query = query.filter(Transaction.product_id == product_id)
    if type is not None:
        query = query.filter(Transaction.type == type)
    if recorded_by is not None:
        query = query.filter(Transaction.recorded_by == recorded_by)
    if since is not None:
        query = query.filter(Transaction.occurred_at >= since)
    if until is not None:
        query = query.filter(Transaction.occurred_at < until)
    return query.order_by(Transaction.occurred_at.desc()).limit(limit).all()
