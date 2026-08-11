"""CRUD endpoints for batches.

A batch is one delivery or production run of a product, carrying the
lot code and expiry date. Stock rows point at a batch, which is what
lets the inventory engine consume the earliest-expiring goods first.

Batches are listed under /batches rather than nested inside a product
because the common questions are cross-product ones ("what expires this
week?"). `?product_id=` narrows it when you do want one product.
"""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.products.batch_schemas import BatchCreate, BatchRead, BatchUpdate
from app.features.products.models import Batch
from app.features.products.router import get_product_or_404
from app.features.users.models import User

router = APIRouter(prefix="/batches", tags=["batches"])


def get_batch_or_404(db: Session, tenant_id: uuid.UUID, batch_id: uuid.UUID) -> Batch:
    batch = (
        db.query(Batch)
        .filter(Batch.id == batch_id, Batch.tenant_id == tenant_id)
        .first()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail="batch not found")
    return batch


@router.post("", response_model=BatchRead, status_code=201)
def create_batch(
    payload: BatchCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Batch:
    # Confirms the product exists *and* belongs to this tenant — a plain
    # foreign key would happily accept another tenant's product id.
    get_product_or_404(db, user.tenant_id, payload.product_id)

    batch = Batch(
        tenant_id=user.tenant_id,
        product_id=payload.product_id,
        batch_code=payload.batch_code,
        expiry_date=payload.expiry_date,
        manufactured_at=payload.manufactured_at,
        unit_cost=payload.unit_cost,
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return batch


@router.get("", response_model=list[BatchRead])
def list_batches(
    product_id: uuid.UUID | None = None,
    expires_before: datetime.date | None = Query(
        default=None, description="Only batches expiring strictly before this date."
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Batch]:
    query = db.query(Batch).filter(Batch.tenant_id == user.tenant_id)
    if product_id is not None:
        query = query.filter(Batch.product_id == product_id)
    if expires_before is not None:
        # Batches with no expiry date never match: "unknown" is not
        # "expiring soon", and treating it as such would raise false alarms.
        query = query.filter(
            Batch.expiry_date.isnot(None), Batch.expiry_date < expires_before
        )
    # Nulls last, so dated batches — the ones that need attention — lead.
    return query.order_by(Batch.expiry_date.asc().nullslast(), Batch.batch_code).all()


@router.get("/{batch_id}", response_model=BatchRead)
def get_batch(
    batch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Batch:
    return get_batch_or_404(db, user.tenant_id, batch_id)


@router.patch("/{batch_id}", response_model=BatchRead)
def update_batch(
    batch_id: uuid.UUID,
    payload: BatchUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Batch:
    batch = get_batch_or_404(db, user.tenant_id, batch_id)

    if payload.batch_code is not None:
        batch.batch_code = payload.batch_code
    # Both dates are nullable, so distinguish "omitted" from "cleared".
    if "expiry_date" in payload.model_fields_set:
        batch.expiry_date = payload.expiry_date
    if "manufactured_at" in payload.model_fields_set:
        batch.manufactured_at = payload.manufactured_at
    if "unit_cost" in payload.model_fields_set:
        batch.unit_cost = payload.unit_cost

    db.commit()
    db.refresh(batch)
    return batch


@router.delete("/{batch_id}", status_code=204)
def delete_batch(
    batch_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> None:
    batch = get_batch_or_404(db, user.tenant_id, batch_id)
    db.delete(batch)
    db.commit()
