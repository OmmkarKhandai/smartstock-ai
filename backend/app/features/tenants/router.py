"""Endpoints for the caller's own tenant.

M2 exposed the full CRUD set here — including `GET /tenants`, which
listed every tenant in the system, and `POST /tenants`, which let
anyone create one. Both were acceptable only because no auth existed
yet. With tokens in place they are straightforward cross-tenant leaks,
so the surface is now just "my tenant":

- tenants are created by POST /auth/signup, nowhere else
- there is no route that reads a tenant other than your own
- deleting a tenant would cascade across every table, so it is left
  out until there is a considered story for it
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import get_current_user, require_role
from app.features.tenants.models import Tenant
from app.features.tenants.schemas import TenantRead, TenantUpdate
from app.features.users.models import User, UserRole

router = APIRouter(prefix="/tenants", tags=["tenants"])


def _get_own_tenant(db: Session, user: User) -> Tenant:
    # A user cannot exist without its tenant (enforced by the FK), so
    # this never returns None for an authenticated caller.
    return db.get(Tenant, user.tenant_id)


@router.get("/me", response_model=TenantRead)
def read_own_tenant(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Tenant:
    return _get_own_tenant(db, user)


@router.patch("/me", response_model=TenantRead)
def update_own_tenant(
    payload: TenantUpdate,
    user: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Tenant:
    tenant = _get_own_tenant(db, user)
    if payload.name is not None:
        tenant.name = payload.name
    if payload.business_type is not None:
        tenant.business_type = payload.business_type
    if payload.currency is not None:
        tenant.currency = payload.currency
    if payload.timezone is not None:
        tenant.timezone = payload.timezone
    db.commit()
    db.refresh(tenant)
    return tenant
