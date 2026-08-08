"""Signup, login, and "who am I" endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token, hash_password, verify_password
from app.features.auth.dependencies import get_current_user
from app.features.auth.schemas import (
    LoginRequest,
    SignupRequest,
    SignupResponse,
    TokenResponse,
)
from app.features.tenants.models import Tenant
from app.features.users.models import User, UserRole
from app.features.users.schemas import UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=SignupResponse, status_code=201)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> SignupResponse:
    """Create a new tenant and its first admin user.

    This is the only way an account comes into existence without an
    existing admin — every later user is created by an admin through
    POST /users.
    """
    tenant = Tenant(name=payload.tenant_name)
    db.add(tenant)
    # flush sends the INSERT so the database assigns tenant.id, without
    # committing — if the user INSERT below fails, both roll back together.
    db.flush()

    user = User(
        tenant_id=tenant.id,
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.tenant_id, user.role.value)
    return SignupResponse(user=UserRead.model_validate(user), access_token=token)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Exchange an email and password for an access token."""
    query = db.query(User).filter(User.email == payload.email)
    if payload.tenant_id is not None:
        query = query.filter(User.tenant_id == payload.tenant_id)
    candidates = query.all()

    # Emails are unique per tenant, not globally, so the same address can
    # exist in two tenants. Ask which one rather than guessing.
    if len(candidates) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email exists in multiple tenants; specify tenant_id",
        )

    user = candidates[0] if candidates else None

    # One generic message for "no such email", "wrong password" and
    # "deactivated": a different error per case would let an attacker
    # discover which addresses are registered.
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="incorrect email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise invalid
    if not user.is_active:
        raise invalid

    return TokenResponse(
        access_token=create_access_token(user.id, user.tenant_id, user.role.value)
    )


@router.get("/me", response_model=UserRead)
def read_current_user(user: User = Depends(get_current_user)) -> User:
    """Return the user the bearer token belongs to."""
    return user
