"""Recording and reading stock estimates.

The estimator itself lives in `ml/` and runs as a job, like forecasting
and maintenance. This is only the place its output lands and is read
back from — the API deliberately does no estimating, so the model can
change without a deployment of the backend.

An estimate never changes stock. See ADR-004.
"""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.quantity import ZERO
from app.features.auth.dependencies import get_current_user
from app.features.inventory.estimate_models import StockEstimate
from app.features.inventory.models import Stock
from app.features.inventory.schemas import StockEstimateCreate, StockEstimateRead
from app.features.inventory.service import resolve_location
from app.features.users.models import User

router = APIRouter(prefix="/stock-estimates", tags=["inventory"])

DEFAULT_LIMIT = 200
MAX_LIMIT = 2000


@router.post("", response_model=StockEstimateRead, status_code=201)
def create_stock_estimate(
    payload: StockEstimateCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StockEstimate:
    resolve_location(
        db,
        user.tenant_id,
        machine_id=payload.machine_id,
        position_id=payload.storage_position_id,
        product_id=payload.product_id,
        batch_id=None,
    )

    if not payload.lower_units <= payload.estimated_units <= payload.upper_units:
        # Also a CHECK constraint. Caught here so the caller gets a 400
        # naming the problem rather than a 500 from an IntegrityError.
        raise HTTPException(
            status_code=400,
            detail="the interval must contain the estimate",
        )

    # What the ledger claims right now, summed across batches — stored
    # beside the estimate so the disagreement is preserved even after
    # stock moves on.
    recorded = sum(
        (
            row.quantity
            for row in db.query(Stock).filter(
                Stock.tenant_id == user.tenant_id,
                Stock.storage_position_id == payload.storage_position_id,
                Stock.product_id == payload.product_id,
            )
        ),
        ZERO,
    )

    estimate = StockEstimate(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        storage_position_id=payload.storage_position_id,
        product_id=payload.product_id,
        estimated_units=payload.estimated_units,
        lower_units=payload.lower_units,
        upper_units=payload.upper_units,
        recorded_units=recorded,
        based_on_check_id=payload.based_on_check_id,
        hours_since_basis=payload.hours_since_basis,
        method=payload.method,
        estimated_at=payload.estimated_at
        or datetime.datetime.now(datetime.timezone.utc),
    )
    db.add(estimate)
    db.commit()
    db.refresh(estimate)
    return estimate


@router.get("", response_model=list[StockEstimateRead])
def list_stock_estimates(
    machine_id: uuid.UUID | None = None,
    storage_position_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StockEstimate]:
    query = db.query(StockEstimate).filter(StockEstimate.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(StockEstimate.machine_id == machine_id)
    if storage_position_id is not None:
        query = query.filter(
            StockEstimate.storage_position_id == storage_position_id
        )
    if product_id is not None:
        query = query.filter(StockEstimate.product_id == product_id)
    # Newest first: an old estimate is superseded, not history worth
    # paging through by default.
    return query.order_by(StockEstimate.estimated_at.desc()).limit(limit).all()
