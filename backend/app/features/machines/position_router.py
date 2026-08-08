"""CRUD endpoints for storage positions.

A storage position is a place stock can sit. The same table models a
flat vending-machine slot and a deeply nested warehouse bin, via a
nullable self-referencing `parent_position_id` (ADR-002):

    Warehouse
      Aisle 3            parent = None
        Rack B           parent = Aisle 3
          Bin 04         parent = Rack B

A nullable parent buys that flexibility at the cost of two things the
database cannot check on its own, both enforced here: a position and
its parent must live on the same machine, and the parent chain must
never form a cycle.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.inventory.models import Stock
from app.features.machines.models import StoragePosition
from app.features.machines.position_schemas import (
    StoragePositionCreate,
    StoragePositionNode,
    StoragePositionRead,
    StoragePositionUpdate,
)
from app.features.machines.router import get_machine_or_404
from app.features.users.models import User

router = APIRouter(prefix="/positions", tags=["positions"])


def get_position_or_404(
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


def _resolve_parent(
    db: Session,
    tenant_id: uuid.UUID,
    machine_id: uuid.UUID,
    parent_position_id: uuid.UUID | None,
) -> None:
    """Reject a parent that is missing, or on a different machine."""
    if parent_position_id is None:
        return
    parent = get_position_or_404(db, tenant_id, parent_position_id)
    if parent.machine_id != machine_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="parent position belongs to a different machine",
        )


def _assert_no_cycle(
    db: Session, position: StoragePosition, new_parent_id: uuid.UUID
) -> None:
    """Reject a re-parent that would make a position its own ancestor.

    Walking up from the proposed parent must never arrive back at the
    position being moved. Without this, "Aisle 3 -> parent Bin 04" would
    detach the whole branch into a ring that no tree query can escape.
    """
    if new_parent_id == position.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="a position cannot be its own parent",
        )

    seen: set[uuid.UUID] = set()
    ancestor_id: uuid.UUID | None = new_parent_id
    while ancestor_id is not None:
        if ancestor_id == position.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="that parent is inside this position, which would form a cycle",
            )
        if ancestor_id in seen:
            # Pre-existing corruption; stop rather than loop forever.
            break
        seen.add(ancestor_id)
        ancestor = db.get(StoragePosition, ancestor_id)
        ancestor_id = ancestor.parent_position_id if ancestor else None


@router.post("", response_model=StoragePositionRead, status_code=201)
def create_position(
    payload: StoragePositionCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> StoragePosition:
    get_machine_or_404(db, user.tenant_id, payload.machine_id)
    _resolve_parent(db, user.tenant_id, payload.machine_id, payload.parent_position_id)

    position = StoragePosition(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        parent_position_id=payload.parent_position_id,
        code=payload.code,
    )
    db.add(position)
    db.commit()
    db.refresh(position)
    return position


@router.get("", response_model=list[StoragePositionRead])
def list_positions(
    machine_id: uuid.UUID | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StoragePosition]:
    """Flat list of positions, optionally for one machine."""
    query = db.query(StoragePosition).filter(StoragePosition.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(StoragePosition.machine_id == machine_id)
    return query.order_by(StoragePosition.code).all()


# Registered before /{position_id} — otherwise "tree" is captured as a
# path parameter and rejected as a malformed UUID.
@router.get("/tree", response_model=list[StoragePositionNode])
def read_position_tree(
    machine_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StoragePositionNode]:
    """The machine's positions nested as they physically sit.

    Built in one query and assembled in memory rather than recursing per
    level: a warehouse has thousands of bins, and a query per node would
    be thousands of round trips.
    """
    get_machine_or_404(db, user.tenant_id, machine_id)

    rows = (
        db.query(StoragePosition)
        .filter(
            StoragePosition.tenant_id == user.tenant_id,
            StoragePosition.machine_id == machine_id,
        )
        .order_by(StoragePosition.code)
        .all()
    )

    nodes = {row.id: StoragePositionNode.model_validate(row) for row in rows}
    roots: list[StoragePositionNode] = []
    for row in rows:
        node = nodes[row.id]
        parent = nodes.get(row.parent_position_id) if row.parent_position_id else None
        if parent is None:
            # Either a genuine top-level position, or its parent sits on
            # another machine; surfacing it beats hiding it entirely.
            roots.append(node)
        else:
            parent.children.append(node)
    return roots


@router.get("/{position_id}", response_model=StoragePositionRead)
def get_position(
    position_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoragePosition:
    return get_position_or_404(db, user.tenant_id, position_id)


@router.patch("/{position_id}", response_model=StoragePositionRead)
def update_position(
    position_id: uuid.UUID,
    payload: StoragePositionUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> StoragePosition:
    position = get_position_or_404(db, user.tenant_id, position_id)

    if payload.code is not None:
        position.code = payload.code

    if "parent_position_id" in payload.model_fields_set:
        if payload.parent_position_id is not None:
            _resolve_parent(
                db, user.tenant_id, position.machine_id, payload.parent_position_id
            )
            _assert_no_cycle(db, position, payload.parent_position_id)
        position.parent_position_id = payload.parent_position_id

    db.commit()
    db.refresh(position)
    return position


@router.delete("/{position_id}", status_code=204)
def delete_position(
    position_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> None:
    position = get_position_or_404(db, user.tenant_id, position_id)

    # Both checks exist so a foreign-key violation surfaces as a clear
    # 409 instead of an IntegrityError escaping as a 500.
    has_children = (
        db.query(StoragePosition)
        .filter(StoragePosition.parent_position_id == position.id)
        .first()
        is not None
    )
    if has_children:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="position still has child positions",
        )

    holds_stock = (
        db.query(Stock).filter(Stock.storage_position_id == position.id).first()
        is not None
    )
    if holds_stock:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="position still holds stock",
        )

    db.delete(position)
    db.commit()
