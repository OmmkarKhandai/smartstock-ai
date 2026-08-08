"""CRUD endpoints for sites.

The tenant comes from the caller's token, never from the URL or the
request body. That is the whole point of the M3 change: a client has no
way to *name* another tenant, so cross-tenant access is impossible by
construction rather than prevented by a check someone has to remember.

Reads are open to any authenticated member of the tenant; writes need
ADMIN or MANAGER.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_role
from app.features.sites.models import Site
from app.features.sites.schemas import SiteCreate, SiteRead, SiteUpdate
from app.features.users.models import User, UserRole

router = APIRouter(prefix="/sites", tags=["sites"])

# Anyone in the tenant may read; only admins and managers may write.
_can_write = require_role(UserRole.ADMIN, UserRole.MANAGER)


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
    payload: SiteCreate,
    user: User = Depends(_can_write),
    db: Session = Depends(get_db),
) -> Site:
    site = Site(tenant_id=user.tenant_id, name=payload.name, address=payload.address)
    db.add(site)
    db.commit()
    db.refresh(site)
    return site


@router.get("", response_model=list[SiteRead])
def list_sites(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Site]:
    return (
        db.query(Site)
        .filter(Site.tenant_id == user.tenant_id)
        .order_by(Site.created_at)
        .all()
    )


@router.get("/{site_id}", response_model=SiteRead)
def get_site(
    site_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Site:
    return _get_site_or_404(db, user.tenant_id, site_id)


@router.patch("/{site_id}", response_model=SiteRead)
def update_site(
    site_id: uuid.UUID,
    payload: SiteUpdate,
    user: User = Depends(_can_write),
    db: Session = Depends(get_db),
) -> Site:
    site = _get_site_or_404(db, user.tenant_id, site_id)
    if payload.name is not None:
        site.name = payload.name
    if payload.address is not None:
        site.address = payload.address
    db.commit()
    db.refresh(site)
    return site


@router.delete("/{site_id}", status_code=204)
def delete_site(
    site_id: uuid.UUID,
    user: User = Depends(_can_write),
    db: Session = Depends(get_db),
) -> None:
    site = _get_site_or_404(db, user.tenant_id, site_id)
    db.delete(site)
    db.commit()
