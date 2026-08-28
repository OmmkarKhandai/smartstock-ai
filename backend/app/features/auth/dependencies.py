"""Request dependencies that turn a bearer token into a real User.

A FastAPI *dependency* is a function the framework runs before your
endpoint. Declaring `user: User = Depends(get_current_user)` in a route
signature means "reject this request unless it carries a valid token,
and hand me the matching user". The endpoint body then never has to
think about authentication.
"""

import datetime
import secrets
import uuid
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.logging import tenant_id_var
from app.core.security import InvalidTokenError, decode_access_token
from app.features.auth.service import is_revoked
from app.features.users.models import User, UserRole

# Reads the `Authorization: Bearer <token>` header. auto_error=False lets
# us raise our own 401 with a WWW-Authenticate header rather than the
# default 403, which is the correct status for "no credentials given".
#
# Public, along with assert_csrf and read_token, because logout needs
# all three: it reads the same credential this does, but must not
# *require* one.
bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORISED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)

# Methods that change something. GET and HEAD are exempt because they
# must not have side effects — if a GET in this API ever did, the CSRF
# rule would be the second-worst problem with it.
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def assert_csrf(request: Request) -> None:
    """Double-submit check for cookie-authenticated mutating requests.

    The header must match the CSRF cookie. An attacker's page can make
    the browser send the cookies, but cannot read them across origins,
    so it cannot produce the matching header.
    """
    if request.method in _SAFE_METHODS:
        return

    cookie_token = request.cookies.get(settings.csrf_cookie_name, "")
    header_token = request.headers.get("x-csrf-token", "")

    # compare_digest, not ==: string comparison short-circuits on the
    # first differing byte, which leaks the token a character at a time
    # to anyone who can measure the difference.
    if not cookie_token or not secrets.compare_digest(cookie_token, header_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="missing or invalid CSRF token",
        )


def read_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> tuple[str | None, bool]:
    """Pull the caller's token out of the header or the cookie.

    Returns the token and whether it came from the cookie, because only
    the cookie is ambient and so only the cookie needs a CSRF check.

    Shared with logout rather than written twice. The two must agree on
    which credential wins: if logout revoked the cookie's token while
    the rest of the app authenticated with the header's, someone would
    log out and stay logged in.
    """
    if credentials is not None:
        return credentials.credentials, False

    cookie = request.cookies.get(settings.session_cookie_name)
    if cookie:
        return cookie, True

    return None, False


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the caller from their credentials, or raise 401.

    Two credentials are accepted, for two kinds of client:

    - `Authorization: Bearer …` — the simulator, the ml job, curl.
    - the httpOnly session cookie — the browser, which must not be able
      to read its own token (see auth/cookies.py).

    The header wins when both are present: it is the explicit one, and a
    stale cookie left in a browser should not quietly override a token a
    caller deliberately attached.

    The token's claims are trusted only as far as the signature check —
    we still load the user from the database on every request, so a
    deactivated or deleted account stops working immediately instead of
    staying valid until its token expires. For the same reason the
    token's `jti` is checked against the revocation list: a signature
    proves a token was issued, never that it is still wanted.
    """
    token, from_cookie = read_token(request, credentials)

    if token is None:
        raise _UNAUTHORISED

    # Only the cookie is ambient — a browser attaches it to requests the
    # user did not intend, so it alone needs CSRF protection.
    if from_cookie:
        assert_csrf(request)

    try:
        claims = decode_access_token(token)
    except InvalidTokenError:
        raise _UNAUTHORISED from None

    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError):
        raise _UNAUTHORISED from None

    # Every token minted since revocation existed carries a jti. One
    # without it can only be a token issued before that change, and it
    # is refused rather than waved through: a token nothing can name is
    # a token nothing can revoke, and accepting it would leave a hole
    # exactly the shape of the feature. The cost is that everyone signs
    # in once after the upgrade, which is bounded and visible, unlike
    # the alternative.
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti:
        raise _UNAUTHORISED

    if is_revoked(db, jti):
        raise _UNAUTHORISED

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _UNAUTHORISED

    # Was every token for this account invalidated after this one was
    # issued? Set by a password change, so a stolen token dies with the
    # password it was minted under. See service.revoke_all_sessions.
    #
    # No clock-skew leeway here, unlike the signature check. Both
    # timestamps are written by this same server, so there is no skew to
    # forgive — and forgiving 30 seconds of it would keep a token alive
    # that a password change was meant to kill.
    if user.sessions_valid_from is not None:
        issued_at = claims.get("iat")
        if not isinstance(issued_at, int):
            raise _UNAUTHORISED
        if issued_at < user.sessions_valid_from.replace(
            tzinfo=datetime.timezone.utc
        ).timestamp():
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
