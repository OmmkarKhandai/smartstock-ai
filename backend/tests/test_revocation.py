"""Tests for token revocation (M14).

A JWT is trusted because it is *signed*, not because the server
remembers issuing it. That is what makes it cheap, and it is also why
logging out used to be a suggestion: the token in someone else's hands
stayed valid until it expired. These tests pin the behaviour that
replaced it.
"""

import datetime
import uuid

import pytest

from app.core.security import CLOCK_SKEW_LEEWAY, create_access_token, decode_access_token
from app.features.auth.models import RevokedToken
from app.features.auth.service import (
    is_revoked,
    purge_expired_revocations,
    revoke,
)

SIGNUP = {
    "tenant_name": "Revocation Co",
    "business_type": "kirana_store",
    "email": "revoke@example.com",
    "password": "supersecret123",
}


def signup(client):
    response = client.post("/auth/signup", json=SIGNUP)
    assert response.status_code == 201, response.text
    return response


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- the token carries something to revoke -------------------------------


def test_every_token_carries_a_unique_id(client):
    first = signup(client).json()["access_token"]
    second = client.post(
        "/auth/login",
        json={"email": SIGNUP["email"], "password": SIGNUP["password"]},
    ).json()["access_token"]

    assert decode_access_token(first)["jti"] != decode_access_token(second)["jti"]


def test_a_token_without_a_jti_is_refused(client, db_session):
    """A token nothing can name is a token nothing can revoke.

    Only a token minted before revocation existed can look like this —
    the signature stops anyone forging one — but accepting it would
    leave a hole exactly the shape of the feature.
    """
    import jwt

    from app.core.config import settings

    user = signup(client).json()["user"]
    now = datetime.datetime.now(datetime.timezone.utc)
    legacy = jwt.encode(
        {
            "sub": user["id"],
            "tenant_id": user["tenant_id"],
            "role": user["role"],
            "iat": now,
            "exp": now + datetime.timedelta(minutes=30),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    assert client.get("/auth/me", headers=bearer(legacy)).status_code == 401


# --- logging out ---------------------------------------------------------


def test_logging_out_with_a_bearer_token_revokes_it(client):
    token = signup(client).json()["access_token"]
    client.cookies.clear()

    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_another_session_is_left_alone(client):
    """Revocation names one token, not an account.

    Logging out of a laptop must not sign the same person out of the
    till, which is the behaviour a whole-account flag would give.
    """
    first = signup(client).json()["access_token"]
    second = client.post(
        "/auth/login",
        json={"email": SIGNUP["email"], "password": SIGNUP["password"]},
    ).json()["access_token"]
    client.cookies.clear()

    client.post("/auth/logout", headers=bearer(first))

    assert client.get("/auth/me", headers=bearer(first)).status_code == 401
    assert client.get("/auth/me", headers=bearer(second)).status_code == 200


def test_logging_out_twice_is_not_an_error(client):
    """A retry on a flaky connection sends the same jti again, and the
    unique constraint would otherwise turn that into a 500."""
    token = signup(client).json()["access_token"]
    client.cookies.clear()

    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204
    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204


def test_logging_out_without_credentials_still_succeeds(client):
    """Logging out is not a privileged act. Someone whose token has
    already expired wants their cookies gone, not a 401 telling them to
    log in first."""
    assert client.post("/auth/logout").status_code == 204


def test_logging_out_with_a_malformed_token_still_succeeds(client):
    assert client.post("/auth/logout", headers=bearer("not-a-jwt")).status_code == 204


def test_a_revoked_token_is_refused_everywhere_not_just_on_me(client):
    """The check lives in get_current_user, so it covers every route
    rather than the one endpoint a test happened to try."""
    token = signup(client).json()["access_token"]
    client.cookies.clear()
    client.post("/auth/logout", headers=bearer(token))

    assert client.get("/sites", headers=bearer(token)).status_code == 401
    assert client.get("/products", headers=bearer(token)).status_code == 401


# --- the service in isolation --------------------------------------------


def test_revoking_records_who_and_when(client, db_session):
    body = signup(client).json()
    claims = decode_access_token(body["access_token"])

    revoke(
        db_session,
        jti=claims["jti"],
        user_id=uuid.UUID(body["user"]["id"]),
        tenant_id=uuid.UUID(body["user"]["tenant_id"]),
        expires_at=datetime.datetime.now(datetime.timezone.utc),
    )

    row = db_session.query(RevokedToken).filter_by(jti=claims["jti"]).one()
    assert row.user_id == uuid.UUID(body["user"]["id"])
    assert row.tenant_id == uuid.UUID(body["user"]["tenant_id"])


def test_an_unrevoked_token_is_not_reported_as_revoked(client, db_session):
    token = signup(client).json()["access_token"]

    assert is_revoked(db_session, decode_access_token(token)["jti"]) is False


def test_expired_rows_are_purged_and_live_ones_are_not(client, db_session):
    """The table is self-limiting: past its own exp a token is refused by
    the signature check, so its row proves nothing."""
    body = signup(client).json()
    user_id = uuid.UUID(body["user"]["id"])
    tenant_id = uuid.UUID(body["user"]["tenant_id"])
    now = datetime.datetime.now(datetime.timezone.utc)

    revoke(
        db_session,
        jti="expired-token",
        user_id=user_id,
        tenant_id=tenant_id,
        expires_at=now - datetime.timedelta(hours=1),
    )
    revoke(
        db_session,
        jti="live-token",
        user_id=user_id,
        tenant_id=tenant_id,
        expires_at=now + datetime.timedelta(hours=1),
    )

    removed = purge_expired_revocations(db_session, now=now)

    assert removed == 1
    assert is_revoked(db_session, "expired-token") is False
    assert is_revoked(db_session, "live-token") is True


def test_a_revoked_row_survives_until_the_clock_skew_leeway_also_passes(
    client, db_session
):
    """decode_access_token grants every token CLOCK_SKEW_LEEWAY past its
    exp, so purging a revocation the instant exp passes would leave a
    revoked token still decodable with nothing left to deny it — the
    exact "starts working again" failure this table exists to prevent.
    """
    body = signup(client).json()
    user_id = uuid.UUID(body["user"]["id"])
    tenant_id = uuid.UUID(body["user"]["tenant_id"])
    now = datetime.datetime.now(datetime.timezone.utc)

    # Past its own exp, but still inside the leeway decode_access_token
    # itself would still accept it under.
    just_expired = now - (CLOCK_SKEW_LEEWAY / 2)

    revoke(
        db_session,
        jti="just-expired-token",
        user_id=user_id,
        tenant_id=tenant_id,
        expires_at=just_expired,
    )

    removed = purge_expired_revocations(db_session, now=now)

    assert removed == 0
    assert is_revoked(db_session, "just-expired-token") is True


@pytest.mark.parametrize(
    "expires_at",
    [
        datetime.datetime(2030, 1, 1, 12, 0, tzinfo=datetime.timezone.utc),
        datetime.datetime(2030, 1, 1, 12, 0),
    ],
    ids=["aware", "naive"],
)
def test_a_revocation_survives_however_its_expiry_was_expressed(
    client, db_session, expires_at
):
    """Aware and naive datetimes must land on the same stored instant.

    Handing Postgres an aware value leaves the conversion to the
    server's timezone setting; getting that wrong purges a revocation
    early, and a token someone revoked starts working again.
    """
    body = signup(client).json()
    jti = f"jti-{expires_at.tzinfo}"

    revoke(
        db_session,
        jti=jti,
        user_id=uuid.UUID(body["user"]["id"]),
        tenant_id=uuid.UUID(body["user"]["tenant_id"]),
        expires_at=expires_at,
    )

    stored = db_session.query(RevokedToken).filter_by(jti=jti).one()
    assert stored.expires_at.replace(tzinfo=None) == datetime.datetime(2030, 1, 1, 12, 0)


# --- what revocation does not claim to do --------------------------------


def test_a_revoked_token_cannot_be_resurrected_by_logging_in_again(client):
    """A fresh login mints a *new* token; it does not un-revoke the old
    one, which is the whole point of naming tokens individually."""
    old = signup(client).json()["access_token"]
    client.cookies.clear()
    client.post("/auth/logout", headers=bearer(old))

    fresh = client.post(
        "/auth/login",
        json={"email": SIGNUP["email"], "password": SIGNUP["password"]},
    ).json()["access_token"]

    assert client.get("/auth/me", headers=bearer(old)).status_code == 401
    assert client.get("/auth/me", headers=bearer(fresh)).status_code == 200


def test_signup_issues_a_usable_token(client):
    """Guards the obvious way to break all of this: a jti check that
    rejects everything would still pass most of the tests above."""
    token = signup(client).json()["access_token"]

    assert client.get("/auth/me", headers=bearer(token)).status_code == 200
