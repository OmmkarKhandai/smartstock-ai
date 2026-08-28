"""Revoking tokens, and checking whether one has been revoked.

Kept apart from the router so the request path and the auth dependency
can both reach it without importing each other.
"""

import datetime
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import CLOCK_SKEW_LEEWAY
from app.features.auth.models import RevokedToken


def _naive_utc(moment: datetime.datetime) -> datetime.datetime:
    """UTC, with the tzinfo dropped, to match the column.

    `expires_at` is a plain `timestamp`, like every other time column in
    this schema, so the values written and compared against it must be
    UTC already. Handing Postgres an aware datetime instead leaves the
    conversion to the server's `timezone` setting — correct on this
    database, which is UTC, and quietly wrong on one that is not.

    That matters more here than elsewhere. A misread timestamp on a
    ledger row shows the wrong hour; a misread one here purges a
    revocation *early*, and a token someone revoked starts working
    again. So this comparison does not depend on a server setting.
    """
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(datetime.timezone.utc).replace(tzinfo=None)


def revoke_all_sessions(
    db: Session, user, now: datetime.datetime | None = None
) -> datetime.datetime:
    """Refuse every token this user already holds. Returns the cutoff.

    Stamps `users.sessions_valid_from`, which `get_current_user` checks
    each token's `iat` against. That is the whole mechanism: no row per
    session, and no way for one to be missed.

    **Truncated to the whole second on purpose.** A JWT stores `iat` as
    an integer number of seconds, so a token minted at 12:00:00.8 claims
    12:00:00. Comparing that against an untruncated cutoff of 12:00:00.5
    would refuse a token issued *after* the cutoff — including the fresh
    one handed back by the endpoint doing the revoking, which would log
    the caller out of the very request they made. Truncating means a
    token issued in the same second survives; that one-second window is
    the cost, and it is far cheaper than the alternative.
    """
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    cutoff = _naive_utc(moment).replace(microsecond=0)
    user.sessions_valid_from = cutoff
    db.commit()
    return cutoff


def is_revoked(db: Session, jti: str) -> bool:
    """Has this exact token been revoked?

    One indexed lookup on every authenticated request. That is the cost
    of revocation existing at all, and it is the same order as the user
    lookup `get_current_user` already does — the alternative, trusting
    the signature alone, is precisely the property being fixed.
    """
    return db.execute(
        select(RevokedToken.id).where(RevokedToken.jti == jti).limit(1)
    ).first() is not None


def revoke(
    db: Session,
    *,
    jti: str,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    expires_at: datetime.datetime,
) -> None:
    """Refuse this token from now on. Revoking twice is not an error.

    A logout retried on a flaky connection sends the same jti again, and
    the second attempt must be harmless. The unique constraint on `jti`
    would otherwise turn an ordinary retry into a 500, so the existing
    row is treated as success — it already says what the caller wanted.
    """
    if is_revoked(db, jti):
        return

    db.add(
        RevokedToken(
            jti=jti,
            user_id=user_id,
            tenant_id=tenant_id,
            expires_at=_naive_utc(expires_at),
        )
    )
    db.commit()


def purge_expired_revocations(db: Session, now: datetime.datetime | None = None) -> int:
    """Drop revocation rows for tokens that have expired anyway.

    Past its own `exp` a token is refused by the signature check, so its
    revocation row proves nothing and only costs space. But
    `decode_access_token` grants every token `CLOCK_SKEW_LEEWAY` past its
    `exp` — the same allowance that keeps a just-issued token from being
    rejected by a verifier whose clock trails the issuer's. A row purged
    the instant `expires_at` passes would leave a revoked token *still
    decodable* under that leeway with nothing left to deny it: exactly
    the "a token someone revoked starts working again" failure this
    table exists to prevent. So a row is kept until the same leeway has
    also passed, matching the window the signature check itself honours.

    Called from logout rather than from a scheduled job, deliberately.
    The table only grows when someone logs out, so logout is exactly the
    moment new garbage appears, and tying the two together means the
    cleanup cannot be forgotten, cannot drift out of sync with the
    token lifetime, and needs no scheduler this project does not have.
    Returns the number of rows removed, which is almost always zero.
    """
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    cutoff = _naive_utc(moment) - CLOCK_SKEW_LEEWAY
    result = db.execute(delete(RevokedToken).where(RevokedToken.expires_at < cutoff))
    db.commit()
    return result.rowcount or 0
