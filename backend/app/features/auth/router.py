"""Signup, login, logout, and "who am I" endpoints."""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.features.auth.cookies import clear_session_cookies, set_session_cookies
from app.features.auth.dependencies import (
    assert_csrf,
    bearer_scheme,
    get_current_user,
    read_token,
)
from app.features.auth.service import (
    purge_expired_revocations,
    revoke,
    revoke_all_sessions,
)
from app.features.auth.schemas import (
    ChangePasswordRequest,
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
def signup(
    payload: SignupRequest, response: Response, db: Session = Depends(get_db)
) -> SignupResponse:
    """Create a new tenant and its first admin user.

    This is the only way an account comes into existence without an
    existing admin — every later user is created by an admin through
    POST /users.
    """
    tenant = Tenant(name=payload.tenant_name, business_type=payload.business_type)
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
    # Both, always. A browser uses the cookie and ignores the body; a
    # machine client reads the body and has no cookie jar. Choosing per
    # client would mean the server guessing what kind of caller it has.
    set_session_cookies(response, token)
    return SignupResponse(user=UserRead.model_validate(user), access_token=token)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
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

    token = create_access_token(user.id, user.tenant_id, user.role.value)
    set_session_cookies(response, token)
    return TokenResponse(access_token=token)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> None:
    """Revoke the caller's token and clear the browser's cookies.

    Logging out now actually revokes. The token's `jti` goes on the
    denylist, so the copy someone took keeps none of its power — which
    matters most in the case where a person logs out *because* they
    think it leaked.

    **Still deliberately unauthenticated.** Logging out is not a
    privileged act, and demanding a valid token to perform it gets the
    failure mode backwards: a caller whose token has expired, or who
    holds something malformed, wants their cookies gone and should not
    be met with a 401 telling them to log in first. So a token that
    cannot be decoded is not an error here — the cookies are cleared and
    the request succeeds. There is nothing to revoke in that case
    anyway, because the signature check already refuses it.

    A cookie-borne logout still passes the CSRF check. The header is not
    ambient and needs none.
    """
    token, from_cookie = read_token(request, credentials)
    if from_cookie:
        assert_csrf(request)

    # Cleared no matter what happens below: this is the part the browser
    # is asking for, and it must not depend on the token still parsing.
    clear_session_cookies(response)

    if token is None:
        return

    try:
        claims = decode_access_token(token)
    except InvalidTokenError:
        # Expired or malformed. Nothing to deny that is not already
        # denied by the signature check.
        return

    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti:
        # Issued before tokens carried a jti. get_current_user refuses
        # those outright, so it is already unusable.
        return

    try:
        user_id = uuid.UUID(claims["sub"])
        tenant_id = uuid.UUID(claims["tenant_id"])
        expires_at = datetime.datetime.fromtimestamp(
            claims["exp"], tz=datetime.timezone.utc
        )
    except (KeyError, ValueError, TypeError, OSError):
        return

    revoke(db, jti=jti, user_id=user_id, tenant_id=tenant_id, expires_at=expires_at)

    # The one moment new garbage appears is the one moment it is swept.
    # See purge_expired_revocations for why this is not a cron job.
    purge_expired_revocations(db)


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Change your own password, ending every other session.

    Until M15 a password could be set once, by an admin creating the
    account, and never changed by anyone — so a shopkeeper who suspected
    their password was known had no way to act on it.

    **Every existing session dies, including this caller's other ones.**
    Changing a password because it leaked has to invalidate the sessions
    that leak may have opened, or the change is theatre. That is one
    stamp on `users.sessions_valid_from` rather than a row per session —
    see `service.revoke_all_sessions`.

    **A fresh token comes back**, so the person who just typed their new
    password is not immediately logged out by their own action. It is
    minted after the cutoff is stamped, which is the order that matters:
    minted first, it would predate the cutoff and be dead on arrival.
    """
    if not verify_password(payload.current_password, user.hashed_password):
        # The same 401 login gives, and deliberately no hint about which
        # half was wrong.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="current password is incorrect",
        )

    user.hashed_password = hash_password(payload.new_password)
    # Stamped before the new token is minted, so the new token's `iat`
    # lands on or after the cutoff rather than before it.
    revoke_all_sessions(db, user)

    token = create_access_token(user.id, user.tenant_id, user.role.value)
    set_session_cookies(response, token)
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserRead)
def read_current_user(user: User = Depends(get_current_user)) -> User:
    """Return the user the caller's token or session cookie belongs to."""
    return user
