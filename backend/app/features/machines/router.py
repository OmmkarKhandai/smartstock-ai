"""CRUD endpoints for machines.

Tenant scoping works exactly as in sites: it comes from the caller's
token, never the URL. A machine's site_id must belong to the same
tenant — checked explicitly, since no database constraint can express
"this FK's tenant_id matches that FK's tenant_id" on its own.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.machines.models import Machine, default_tracking_mode
from app.features.machines.schemas import MachineCreate, MachineRead, MachineUpdate
from app.features.sites.models import Site
from app.features.users.models import User

router = APIRouter(prefix="/machines", tags=["machines"])


def get_machine_or_404(
    db: Session, tenant_id: uuid.UUID, machine_id: uuid.UUID
) -> Machine:
    machine = (
        db.query(Machine)
        .filter(Machine.id == machine_id, Machine.tenant_id == tenant_id)
        .first()
    )
    if machine is None:
        raise HTTPException(status_code=404, detail="machine not found")
    return machine


def _assert_site_in_tenant(db: Session, tenant_id: uuid.UUID, site_id: uuid.UUID) -> None:
    site = db.query(Site).filter(Site.id == site_id, Site.tenant_id == tenant_id).first()
    if site is None:
        raise HTTPException(status_code=400, detail="site does not belong to this tenant")


@router.post("", response_model=MachineRead, status_code=201)
def create_machine(
    payload: MachineCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Machine:
    _assert_site_in_tenant(db, user.tenant_id, payload.site_id)
    machine = Machine(
        tenant_id=user.tenant_id,
        site_id=payload.site_id,
        type=payload.type,
        name=payload.name,
        config=payload.config,
        tracking_mode=payload.tracking_mode or default_tracking_mode(payload.type),
    )
    db.add(machine)
    db.commit()
    db.refresh(machine)
    return machine


@router.get("", response_model=list[MachineRead])
def list_machines(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Machine]:
    return (
        db.query(Machine)
        .filter(Machine.tenant_id == user.tenant_id)
        .order_by(Machine.created_at)
        .all()
    )


@router.get("/{machine_id}", response_model=MachineRead)
def get_machine(
    machine_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Machine:
    return get_machine_or_404(db, user.tenant_id, machine_id)


@router.patch("/{machine_id}", response_model=MachineRead)
def update_machine(
    machine_id: uuid.UUID,
    payload: MachineUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Machine:
    machine = get_machine_or_404(db, user.tenant_id, machine_id)
    if payload.site_id is not None:
        _assert_site_in_tenant(db, user.tenant_id, payload.site_id)
        machine.site_id = payload.site_id
    if payload.type is not None:
        machine.type = payload.type
    if payload.name is not None:
        machine.name = payload.name
    if payload.config is not None:
        machine.config = payload.config
    # Changing the type does NOT re-derive the tracking mode. The default
    # applies to a location nobody has had an opinion about yet; silently
    # overturning an explicit choice because a label changed would be the
    # app second-guessing the person who set it.
    if payload.tracking_mode is not None:
        machine.tracking_mode = payload.tracking_mode
    db.commit()
    db.refresh(machine)
    return machine


@router.delete("/{machine_id}", status_code=204)
def delete_machine(
    machine_id: uuid.UUID,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> None:
    machine = get_machine_or_404(db, user.tenant_id, machine_id)
    db.delete(machine)
    db.commit()
