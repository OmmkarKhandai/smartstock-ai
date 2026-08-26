"""Password hashing and JSON Web Token (JWT) helpers.

Two separate jobs live here, both pure functions with no database access:

1. **Hashing** — we never store a password. We store a *hash*: a one-way
   scramble that cannot be reversed. To check a login we hash the
   attempt and compare. `bcrypt` deliberately makes hashing slow, which
   makes brute-force guessing expensive.

2. **Tokens** — after a successful login the server hands the client a
   JWT: a string containing claims (who the user is, when it expires)
   plus a signature made with our secret key. Anyone can *read* a JWT;
   only someone holding the secret can *forge* one. So a token proves
   identity without the server storing any session state.

   Every token also carries a `jti`, a unique id for that one token.
   That is the hook revocation hangs on: without it, one token is
   indistinguishable from the next and "log me out" can only mean
   "forget the cookie". See `app/features/auth/models.py`.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import settings

# bcrypt truncates anything past 72 bytes, silently ignoring the rest.
# We reject longer passwords instead, so nobody is fooled into thinking
# their 200-character passphrase is fully protecting the account.
MAX_PASSWORD_BYTES = 72

# Tolerance for clocks that disagree. `iat` and `exp` are absolute
# timestamps, so a verifier whose clock trails the issuer's sees a
# just-issued token as "not yet valid" and rejects it. That is not
# hypothetical: WSL2 periodically resyncs the guest clock to the host
# and can step it backwards by a fraction of a second, which made this
# project's own test suite fail roughly one run in five.
#
# Real deployments hit the same thing whenever the machine minting
# tokens and the machine checking them drift apart. The leeway is
# applied to exp as well, so tokens stay usable this much past expiry —
# a fair trade at this scale.
CLOCK_SKEW_LEEWAY = timedelta(seconds=30)


class InvalidTokenError(Exception):
    """Raised when a token is malformed, expired, or badly signed."""


def hash_password(password: str) -> str:
    """Hash a plaintext password for storage."""
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_PASSWORD_BYTES:
        raise ValueError(
            f"password must be at most {MAX_PASSWORD_BYTES} bytes"
        )
    # gensalt() makes a fresh random salt per password, so two users with
    # the same password still get different hashes.
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    """Return True if `password` matches the stored hash."""
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(password_bytes, hashed_password.encode("utf-8"))
    except ValueError:
        # Stored value isn't a valid bcrypt hash (corrupt or hand-edited
        # row). Treat it as "does not match" rather than crashing.
        return False


def create_access_token(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str) -> str:
    """Build a signed access token for a user.

    `sub` (subject) is the standard JWT claim for "who this is about".
    tenant_id and role ride along so routes can authorise a request
    without a second database lookup for the common case.
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        # A unique id for this token, so it can be named and revoked
        # later. A JWT is otherwise indistinguishable from every other
        # token minted for the same user in the same second, and logging
        # out could only ever mean "drop the cookie" — the copy an
        # attacker took would keep working until it expired.
        #
        # uuid4, not a counter: revocation rows are public-ish in the
        # sense that they are handed to a database, and a guessable jti
        # would let someone revoke another user's live session.
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify a token's signature and expiry, returning its claims.

    Raises InvalidTokenError for anything untrustworthy, so callers have
    one error type to catch instead of PyJWT's several.
    """
    try:
        return jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            leeway=CLOCK_SKEW_LEEWAY,
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(str(exc)) from exc
