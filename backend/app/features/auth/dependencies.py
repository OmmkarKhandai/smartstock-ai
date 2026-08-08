"""Request dependencies that turn a bearer token into a real User.

A FastAPI *dependency* is a function the framework runs before your
endpoint. Declaring `user: User = Depends(get_current_user)` in a route
signature means "reject this request unless it carries a valid token,
and hand me the matching user". The endpoint body then never has to
think about authentication.
"""

import uuid
from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.logging import tenant_id_var
from app.core.security import InvalidTokenError, decode_access_token
from app.features.users.models import User, UserRole

# Reads the `Authorization: Bearer <token>` header. auto_error=False lets
# us raise our own 401 with a WWW-Authenticate header rather than the
# default 403, which is the correct status for "no credentials given".
_bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORISED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the caller from their bearer token, or raise 401.

    The token's claims are trusted only as far as the signature check —
    we still load the user from the database on every request, so a
    deactivated or deleted account stops working immediately instead of
    staying valid until its token expires.
    """
    if credentials is None:
        raise _UNAUTHORISED

    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise _UNAUTHORISED from None

    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError):
        raise _UNAUTHORISED from None

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _UNAUTHORISED

    # Every log line for the rest of this request carries the tenant, so
    # "what went wrong for this customer" is a search rather than an
    # archaeology exercise. Set here because this is the first point the
    # tenant is known *and verified* — trusting the token's claim without
    # the database lookup would let a stale token mislabel the logs.
    tenant_id_var.set(str(user.tenant_id))
    return user


def require_role(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Build a dependency that allows only the given roles.

    Used as `Depends(require_role(UserRole.ADMIN))`. Returns 403, not
    401: the caller proved who they are, they just aren't permitted.
    """

    def check_role(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="insufficient permissions for this operation",
            )
        return user

    return check_role


# The two gates the whole app uses, built once so every feature applies
# the same policy — a per-router copy would eventually drift.
require_admin = require_role(UserRole.ADMIN)
require_manager = require_role(UserRole.ADMIN, UserRole.MANAGER)
