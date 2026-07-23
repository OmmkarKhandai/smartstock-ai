"""CRUD endpoints for machines.

Nested under /tenants/{tenant_id}/machines, same reasoning as sites.
A machine's site_id must belong to the same tenant — checked
explicitly since there is no database constraint that can enforce
"this FK's tenant_id matches that FK's tenant_id" on its own.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.machines.models import Machine
from app.features.machines.schemas import MachineCreate, MachineRead, MachineUpdate
from app.features.sites.models import Site
from app.features.tenants.router import get_tenant_or_404

router = APIRouter(prefix="/tenants/{tenant_id}/machines", tags=["machines"])


def _get_machine_or_404(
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
    tenant_id: uuid.UUID, payload: MachineCreate, db: Session = Depends(get_db)
) -> Machine:
    get_tenant_or_404(db, tenant_id)
    _assert_site_in_tenant(db, tenant_id, payload.site_id)
    machine = Machine(
        tenant_id=tenant_id,
        site_id=payload.site_id,
        type=payload.type,
        name=payload.name,
        config=payload.config,
    )
    db.add(machine)
    db.commit()
    db.refresh(machine)
    return machine


@router.get("", response_model=list[MachineRead])
def list_machines(tenant_id: uuid.UUID, db: Session = Depends(get_db)) -> list[Machine]:
    get_tenant_or_404(db, tenant_id)
    return (
        db.query(Machine)
        .filter(Machine.tenant_id == tenant_id)
        .order_by(Machine.created_at)
        .all()
    )


@router.get("/{machine_id}", response_model=MachineRead)
def get_machine(
    tenant_id: uuid.UUID, machine_id: uuid.UUID, db: Session = Depends(get_db)
) -> Machine:
    return _get_machine_or_404(db, tenant_id, machine_id)


@router.patch("/{machine_id}", response_model=MachineRead)
def update_machine(
    tenant_id: uuid.UUID,
    machine_id: uuid.UUID,
    payload: MachineUpdate,
    db: Session = Depends(get_db),
) -> Machine:
    machine = _get_machine_or_404(db, tenant_id, machine_id)
    if payload.site_id is not None:
        _assert_site_in_tenant(db, tenant_id, payload.site_id)
        machine.site_id = payload.site_id
    if payload.type is not None:
        machine.type = payload.type
    if payload.name is not None:
        machine.name = payload.name
    if payload.config is not None:
        machine.config = payload.config
    db.commit()
    db.refresh(machine)
    return machine


@router.delete("/{machine_id}", status_code=204)
def delete_machine(
    tenant_id: uuid.UUID, machine_id: uuid.UUID, db: Session = Depends(get_db)
) -> None:
    machine = _get_machine_or_404(db, tenant_id, machine_id)
    db.delete(machine)
    db.commit()
