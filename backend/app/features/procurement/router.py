"""Suppliers and purchase orders.

A purchase order moves draft -> placed -> received, or is cancelled on
the way. The transitions are explicit endpoints rather than a PATCH on
`status`, because each one *does* something: placing stamps a time,
receiving moves stock. A settable status field would let a client mark
an order received without any goods arriving.

**Receiving writes restock transactions** through the same inventory
engine as everything else. There is deliberately no second path into
stock levels — if goods arriving did not go through the ledger, the
ledger would stop being the record of truth.
"""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.inventory.models import Transaction, TransactionType
from app.features.inventory.service import apply_delta, get_or_create_stock_row
from app.features.procurement.models import (
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    Supplier,
)
from app.features.procurement.schemas import (
    PurchaseOrderCreate,
    PurchaseOrderRead,
    ReceiveRequest,
    SupplierCreate,
    SupplierRead,
    SupplierUpdate,
)
from app.features.products.models import Batch, Product
from app.features.machines.models import StoragePosition
from app.features.users.models import User

router = APIRouter(tags=["procurement"])


# --- suppliers ----------------------------------------------------------


def _get_supplier_or_404(
    db: Session, tenant_id: uuid.UUID, supplier_id: uuid.UUID
) -> Supplier:
    supplier = (
        db.query(Supplier)
        .filter(Supplier.id == supplier_id, Supplier.tenant_id == tenant_id)
        .first()
    )
    if supplier is None:
        raise HTTPException(status_code=404, detail="supplier not found")
    return supplier


@router.post("/suppliers", response_model=SupplierRead, status_code=201)
def create_supplier(
    payload: SupplierCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Supplier:
    clash = (
        db.query(Supplier)
        .filter(Supplier.tenant_id == user.tenant_id, Supplier.name == payload.name)
        .first()
    )
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="a supplier with that name already exists in this tenant",
        )

    supplier = Supplier(
        tenant_id=user.tenant_id,
        name=payload.name,
        contact_email=payload.contact_email,
        lead_time_days=payload.lead_time_days,
        is_active=True,
    )
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


@router.get("/suppliers", response_model=list[SupplierRead])
def list_suppliers(
    is_active: bool | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Supplier]:
    query = db.query(Supplier).filter(Supplier.tenant_id == user.tenant_id)
    if is_active is not None:
        query = query.filter(Supplier.is_active == is_active)
    return query.order_by(Supplier.name).all()


@router.get("/suppliers/{supplier_id}", response_model=SupplierRead)
def get_supplier(
    supplier_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Supplier:
    return _get_supplier_or_404(db, user.tenant_id, supplier_id)


@router.patch("/suppliers/{supplier_id}", response_model=SupplierRead)
def update_supplier(
    supplier_id: uuid.UUID,
    payload: SupplierUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Supplier:
    supplier = _get_supplier_or_404(db, user.tenant_id, supplier_id)

    if payload.name is not None:
        supplier.name = payload.name
    if "contact_email" in payload.model_fields_set:
        supplier.contact_email = payload.contact_email
    if payload.lead_time_days is not None:
        supplier.lead_time_days = payload.lead_time_days
    if payload.is_active is not None:
        supplier.is_active = payload.is_active

    db.commit()
    db.refresh(supplier)
    return supplier


@router.delete("/suppliers/{supplier_id}", status_code=204)
def delete_supplier(
    supplier_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> None:
    supplier = _get_supplier_or_404(db, user.tenant_id, supplier_id)

    has_orders = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.supplier_id == supplier.id)
        .first()
        is not None
    )
    if has_orders:
        # Deleting would orphan the order history. Deactivating keeps it
        # readable while taking the supplier out of use.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="supplier has purchase orders; deactivate it instead",
        )

    db.delete(supplier)
    db.commit()


# --- purchase orders ----------------------------------------------------


def _get_order_or_404(
    db: Session, tenant_id: uuid.UUID, order_id: uuid.UUID
) -> PurchaseOrder:
    order = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.id == order_id, PurchaseOrder.tenant_id == tenant_id)
        .first()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="purchase order not found")
    return order


def _resolve_position(
    db: Session, tenant_id: uuid.UUID, position_id: uuid.UUID
) -> StoragePosition:
    position = (
        db.query(StoragePosition)
        .filter(
            StoragePosition.id == position_id, StoragePosition.tenant_id == tenant_id
        )
        .first()
    )
    if position is None:
        raise HTTPException(status_code=404, detail="storage position not found")
    return position


@router.post("/purchase-orders", response_model=PurchaseOrderRead, status_code=201)
def create_purchase_order(
    payload: PurchaseOrderCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    supplier = _get_supplier_or_404(db, user.tenant_id, payload.supplier_id)
    if not supplier.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="supplier is not active",
        )

    if payload.destination_position_id is not None:
        _resolve_position(db, user.tenant_id, payload.destination_position_id)

    product_ids = [line.product_id for line in payload.lines]
    if len(set(product_ids)) != len(product_ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="a product appears more than once; combine it into one line",
        )

    owned = {
        product_id
        for (product_id,) in db.query(Product.id)
        .filter(Product.id.in_(product_ids), Product.tenant_id == user.tenant_id)
        .all()
    }
    missing = set(product_ids) - owned
    if missing:
        raise HTTPException(status_code=404, detail="product not found")

    order = PurchaseOrder(
        tenant_id=user.tenant_id,
        supplier_id=supplier.id,
        destination_position_id=payload.destination_position_id,
        status=PurchaseOrderStatus.DRAFT,
        reference=payload.reference,
        expected_at=payload.expected_at,
        lines=[
            PurchaseOrderLine(
                tenant_id=user.tenant_id,
                product_id=line.product_id,
                quantity_ordered=line.quantity_ordered,
                quantity_received=0,
            )
            for line in payload.lines
        ],
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


@router.get("/purchase-orders", response_model=list[PurchaseOrderRead])
def list_purchase_orders(
    status_: PurchaseOrderStatus | None = Query(default=None, alias="status"),
    supplier_id: uuid.UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PurchaseOrder]:
    query = db.query(PurchaseOrder).filter(PurchaseOrder.tenant_id == user.tenant_id)
    if status_ is not None:
        query = query.filter(PurchaseOrder.status == status_)
    if supplier_id is not None:
        query = query.filter(PurchaseOrder.supplier_id == supplier_id)
    return query.order_by(PurchaseOrder.created_at.desc()).all()


@router.get("/purchase-orders/{order_id}", response_model=PurchaseOrderRead)
def get_purchase_order(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    return _get_order_or_404(db, user.tenant_id, order_id)


@router.post("/purchase-orders/{order_id}/place", response_model=PurchaseOrderRead)
def place_purchase_order(
    order_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    order = _get_order_or_404(db, user.tenant_id, order_id)
    if order.status is not PurchaseOrderStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"only a draft order can be placed (this one is {order.status.value})",
        )

    order.status = PurchaseOrderStatus.PLACED
    order.placed_at = datetime.datetime.now(datetime.timezone.utc)
    db.commit()
    db.refresh(order)
    return order


@router.post("/purchase-orders/{order_id}/cancel", response_model=PurchaseOrderRead)
def cancel_purchase_order(
    order_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    order = _get_order_or_404(db, user.tenant_id, order_id)
    if order.status is PurchaseOrderStatus.RECEIVED:
        # The goods are on the shelf. Cancelling would be a lie, and
        # reversing it is an adjustment, not a cancellation.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="a received order cannot be cancelled",
        )

    order.status = PurchaseOrderStatus.CANCELLED
    db.commit()
    db.refresh(order)
    return order


@router.post("/purchase-orders/{order_id}/receive", response_model=PurchaseOrderRead)
def receive_purchase_order(
    order_id: uuid.UUID,
    payload: ReceiveRequest,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PurchaseOrder:
    """Book goods in, writing a restock transaction for each line."""
    order = _get_order_or_404(db, user.tenant_id, order_id)
    if order.status is not PurchaseOrderStatus.PLACED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "only a placed order can be received "
                f"(this one is {order.status.value})"
            ),
        )

    position_id = payload.destination_position_id or order.destination_position_id
    if position_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="no destination position: goods must arrive somewhere",
        )
    position = _resolve_position(db, user.tenant_id, position_id)

    lines_by_product = {line.product_id: line for line in order.lines}
    if payload.lines is None:
        # No detail given means everything arrived as ordered.
        received = {
            line.product_id: line.quantity_ordered for line in order.lines
        }
    else:
        received = {}
        for entry in payload.lines:
            if entry.product_id not in lines_by_product:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="a receipt line names a product that is not on the order",
                )
            received[entry.product_id] = entry.quantity_received

    batch: Batch | None = None
    if payload.batch_id is not None:
        batch = (
            db.query(Batch)
            .filter(Batch.id == payload.batch_id, Batch.tenant_id == user.tenant_id)
            .first()
        )
        if batch is None:
            raise HTTPException(status_code=404, detail="batch not found")
        if batch.product_id not in lines_by_product:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="that batch is for a product not on this order",
            )

    now = datetime.datetime.now(datetime.timezone.utc)
    for product_id, quantity in received.items():
        line = lines_by_product[product_id]
        line.quantity_received = quantity
        if quantity <= 0:
            continue

        # A batch belongs to one product, so on a multi-product receipt
        # it applies only to its own line; the others book in untracked.
        batch_id = batch.id if batch is not None and batch.product_id == product_id else None

        stock = get_or_create_stock_row(
            db,
            user.tenant_id,
            machine_id=position.machine_id,
            position_id=position.id,
            product_id=product_id,
            batch_id=batch_id,
        )
        apply_delta(stock, quantity)
        db.add(
            Transaction(
                tenant_id=user.tenant_id,
                machine_id=position.machine_id,
                storage_position_id=position.id,
                product_id=product_id,
                batch_id=batch_id,
                type=TransactionType.RESTOCK,
                quantity=quantity,
                occurred_at=now,
            )
        )

    order.status = PurchaseOrderStatus.RECEIVED
    order.received_at = now
    order.destination_position_id = position.id
    db.commit()
    db.refresh(order)
    return order
