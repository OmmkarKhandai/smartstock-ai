"""CRUD endpoints for the product catalogue.

Products are what a tenant sells or stores; they are not tied to any
machine. `sku` is the tenant's own code and is required; `barcode` is
an optional EAN/UPC. Both are unique per tenant.

Uniqueness is enforced by the database, but we check first so a clash
comes back as a clear 409 rather than an IntegrityError surfacing as a
500. The database constraint is still the real guarantee — the check
only improves the message.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.products.models import Product
from app.features.products.schemas import ProductCreate, ProductRead, ProductUpdate
from app.features.users.models import User

router = APIRouter(prefix="/products", tags=["products"])


def get_product_or_404(
    db: Session, tenant_id: uuid.UUID, product_id: uuid.UUID
) -> Product:
    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.tenant_id == tenant_id)
        .first()
    )
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")
    return product


def _assert_unique(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    sku: str | None,
    barcode: str | None,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """Reject a sku or barcode already used by another product.

    `exclude_id` lets an update ignore the row being edited, so saving a
    product without changing its sku doesn't collide with itself.
    """
    for field, value in (("sku", sku), ("barcode", barcode)):
        if value is None:
            # A null barcode means "not known". Postgres treats nulls as
            # distinct in a unique constraint, so any number of products
            # may have none — that is intended, not a gap.
            continue
        query = db.query(Product).filter(
            Product.tenant_id == tenant_id,
            getattr(Product, field) == value,
        )
        if exclude_id is not None:
            query = query.filter(Product.id != exclude_id)
        if query.first() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"a product with that {field} already exists in this tenant",
            )


@router.post("", response_model=ProductRead, status_code=201)
def create_product(
    payload: ProductCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Product:
    _assert_unique(db, user.tenant_id, sku=payload.sku, barcode=payload.barcode)
    product = Product(
        tenant_id=user.tenant_id,
        sku=payload.sku,
        name=payload.name,
        barcode=payload.barcode,
        unit=payload.unit,
        sold_loose=payload.sold_loose,
        sale_price=payload.sale_price,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.get("", response_model=list[ProductRead])
def list_products(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Product]:
    return (
        db.query(Product)
        .filter(Product.tenant_id == user.tenant_id)
        .order_by(Product.sku)
        .all()
    )


@router.get("/{product_id}", response_model=ProductRead)
def get_product(
    product_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Product:
    return get_product_or_404(db, user.tenant_id, product_id)


@router.patch("/{product_id}", response_model=ProductRead)
def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Product:
    product = get_product_or_404(db, user.tenant_id, product_id)
    _assert_unique(
        db,
        user.tenant_id,
        sku=payload.sku,
        barcode=payload.barcode,
        exclude_id=product.id,
    )

    if payload.sku is not None:
        product.sku = payload.sku
    if payload.name is not None:
        product.name = payload.name
    # barcode is nullable, so "not provided" and "clear it" both arrive
    # as None. model_fields_set distinguishes them.
    if "barcode" in payload.model_fields_set:
        product.barcode = payload.barcode
    if payload.unit is not None:
        product.unit = payload.unit
    if payload.sold_loose is not None:
        product.sold_loose = payload.sold_loose
    # Nullable, so "not sent" and "clear the price" both arrive as None.
    # model_fields_set tells them apart, same as barcode.
    if "sale_price" in payload.model_fields_set:
        product.sale_price = payload.sale_price

    db.commit()
    db.refresh(product)
    return product


@router.delete("/{product_id}", status_code=204)
def delete_product(
    product_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> None:
    product = get_product_or_404(db, user.tenant_id, product_id)
    db.delete(product)
    db.commit()
