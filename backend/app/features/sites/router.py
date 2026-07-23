"""CRUD endpoints for sites.

Nested under /tenants/{tenant_id}/sites so every request is explicitly
scoped to a tenant at the URL level — there is no auth/session context
to derive the tenant from yet (that arrives in M3).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.sites.models import Site
from app.features.sites.schemas import SiteCreate, SiteRead, SiteUpdate
from app.features.tenants.router import get_tenant_or_404

router = APIRouter(prefix="/tenants/{tenant_id}/sites", tags=["sites"])


def _get_site_or_404(db: Session, tenant_id: uuid.UUID, site_id: uuid.UUID) -> Site:
    site = (
        db.query(Site)
        .filter(Site.id == site_id, Site.tenant_id == tenant_id)
        .first()
    )
    if site is None:
        raise HTTPException(status_code=404, detail="site not found")
    return site


@router.post("", response_model=SiteRead, status_code=201)
def create_site(
    tenant_id: uuid.UUID, payload: SiteCreate, db: Session = Depends(get_db)
) -> Site:
    get_tenant_or_404(db, tenant_id)
    site = Site(tenant_id=tenant_id, name=payload.name, address=payload.address)
    db.add(site)
    db.commit()
    db.refresh(site)
    return site


@router.get("", response_model=list[SiteRead])
def list_sites(tenant_id: uuid.UUID, db: Session = Depends(get_db)) -> list[Site]:
    get_tenant_or_404(db, tenant_id)
    return (
        db.query(Site)
        .filter(Site.tenant_id == tenant_id)
        .order_by(Site.created_at)
        .all()
    )


@router.get("/{site_id}", response_model=SiteRead)
def get_site(
    tenant_id: uuid.UUID, site_id: uuid.UUID, db: Session = Depends(get_db)
) -> Site:
    return _get_site_or_404(db, tenant_id, site_id)


@router.patch("/{site_id}", response_model=SiteRead)
def update_site(
    tenant_id: uuid.UUID,
    site_id: uuid.UUID,
    payload: SiteUpdate,
    db: Session = Depends(get_db),
) -> Site:
    site = _get_site_or_404(db, tenant_id, site_id)
    if payload.name is not None:
        site.name = payload.name
    if payload.address is not None:
        site.address = payload.address
    db.commit()
    db.refresh(site)
    return site


@router.delete("/{site_id}", status_code=204)
def delete_site(
    tenant_id: uuid.UUID, site_id: uuid.UUID, db: Session = Depends(get_db)
) -> None:
    site = _get_site_or_404(db, tenant_id, site_id)
    db.delete(site)
    db.commit()
