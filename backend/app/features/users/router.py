"""User management inside a tenant.

Every route here is scoped to the caller's own tenant, taken from their
token. There is no route that can reach a user in another tenant, which
is what makes the isolation structural rather than a filter someone can
forget to apply.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import hash_password
from app.features.auth.dependencies import get_current_user, require_role
from app.features.users.models import User, UserRole
from app.features.users.schemas import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


def _get_user_or_404(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> User:
    user = (
        db.query(User)
        .filter(User.id == user_id, User.tenant_id == tenant_id)
        .first()
    )
    if user is None:
        # A user in another tenant is reported as 404, not 403 — telling
        # the caller "exists, but not yours" would leak that it exists.
        raise HTTPException(status_code=404, detail="user not found")
    return user


@router.post("", response_model=UserRead, status_code=201)
def create_user(
    payload: UserCreate,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> User:
    """Create a user in the admin's own tenant."""
    already_exists = (
        db.query(User)
        .filter(User.tenant_id == admin.tenant_id, User.email == payload.email)
        .first()
    )
    if already_exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="a user with that email already exists in this tenant",
        )

    user = User(
        tenant_id=admin.tenant_id,
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("", response_model=list[UserRead])
def list_users(
    caller: User = Depends(require_role(UserRole.ADMIN, UserRole.MANAGER)),
    db: Session = Depends(get_db),
) -> list[User]:
    return (
        db.query(User)
        .filter(User.tenant_id == caller.tenant_id)
        .order_by(User.created_at)
        .all()
    )


@router.get("/{user_id}", response_model=UserRead)
def get_user(
    user_id: uuid.UUID,
    caller: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Anyone may read their own record; admins and managers read any."""
    if user_id != caller.id and caller.role not in (UserRole.ADMIN, UserRole.MANAGER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="insufficient permissions for this operation",
        )
    return _get_user_or_404(db, caller.tenant_id, user_id)


@router.patch("/{user_id}", response_model=UserRead)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> User:
    user = _get_user_or_404(db, admin.tenant_id, user_id)

    # Guard against an admin locking their own tenant out of admin access.
    if user.id == admin.id:
        if payload.role is not None and payload.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="an admin cannot demote themselves",
            )
        if payload.is_active is False:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="an admin cannot deactivate themselves",
            )

    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active

    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: uuid.UUID,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> None:
    user = _get_user_or_404(db, admin.tenant_id, user_id)
    if user.id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="an admin cannot delete themselves",
        )
    db.delete(user)
    db.commit()
