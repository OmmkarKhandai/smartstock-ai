"""Tests for changing your own password (M15 step 1).

Until this existed a password was set once, by an admin creating the
account, and could never be changed by anyone — so someone who suspected
their password was known had no way to act on it.

Changing it ends every session the account has, which is the part worth
pinning: a password changed *because* it leaked has to invalidate the
sessions that leak may have opened, or the change is theatre.
"""

import datetime
import uuid

from app.core.security import decode_access_token
from app.features.users.models import User

SIGNUP = {
    "tenant_name": "Password Co",
    "business_type": "kirana_store",
    "email": "owner@example.com",
    "password": "supersecret123",
}
NEW_PASSWORD = "an-entirely-different-one"


def signup(client):
    response = client.post("/auth/signup", json=SIGNUP)
    assert response.status_code == 201, response.text
    return response.json()


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def change(client, token, current=SIGNUP["password"], new=NEW_PASSWORD):
    return client.post(
        "/auth/change-password",
        json={"current_password": current, "new_password": new},
        headers=bearer(token),
    )


# --- the change itself ---------------------------------------------------


def test_the_new_password_works_and_the_old_one_stops(client):
    token = signup(client)["access_token"]
    client.cookies.clear()

    assert change(client, token).status_code == 200

    old = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    )
    assert old.status_code == 401

    fresh = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": NEW_PASSWORD}
    )
    assert fresh.status_code == 200


def test_the_wrong_current_password_is_refused(client):
    """A bearer token is not the same evidence as knowing the password.
    Someone holding a token taken through XSS must not be able to set a
    new one and keep the account."""
    token = signup(client)["access_token"]
    client.cookies.clear()

    response = change(client, token, current="not-the-password")

    assert response.status_code == 401
    # The password really did not change.
    assert client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    ).status_code == 200


def test_changing_a_password_needs_a_token_at_all(client):
    signup(client)
    client.cookies.clear()

    response = client.post(
        "/auth/change-password",
        json={"current_password": SIGNUP["password"], "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 401


def test_a_too_short_new_password_is_refused(client):
    token = signup(client)["access_token"]
    client.cookies.clear()

    assert change(client, token, new="short").status_code == 422


# --- what it does to sessions -------------------------------------------


def test_every_other_session_dies(client):
    """The whole point: a leaked password's sessions must not outlive
    the password itself."""
    first = signup(client)["access_token"]
    client.cookies.clear()
    second = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    ).json()["access_token"]
    client.cookies.clear()

    # Both work beforehand.
    assert client.get("/auth/me", headers=bearer(first)).status_code == 200
    assert client.get("/auth/me", headers=bearer(second)).status_code == 200

    change(client, first)
    client.cookies.clear()

    assert client.get("/auth/me", headers=bearer(first)).status_code == 401
    assert client.get("/auth/me", headers=bearer(second)).status_code == 401


def test_the_caller_gets_a_working_token_back(client):
    """Minted after the cutoff is stamped. Minted before, it would
    predate the cutoff and be dead on arrival — logging the caller out
    by their own action."""
    token = signup(client)["access_token"]
    client.cookies.clear()

    replacement = change(client, token).json()["access_token"]
    client.cookies.clear()

    assert client.get("/auth/me", headers=bearer(replacement)).status_code == 200


def test_the_cutoff_is_stamped_on_the_user(client, db_session):
    body = signup(client)
    client.cookies.clear()

    before = db_session.get(User, uuid.UUID(body["user"]["id"]))
    assert before.sessions_valid_from is None

    change(client, body["access_token"])

    db_session.expire_all()
    after = db_session.get(User, uuid.UUID(body["user"]["id"]))
    assert after.sessions_valid_from is not None
    # Truncated to the whole second, because a JWT's `iat` is integer
    # seconds and an untruncated cutoff would refuse the very token the
    # endpoint just handed back.
    assert after.sessions_valid_from.microsecond == 0


def test_a_token_issued_after_the_change_still_works(client, db_session):
    """The cutoff must not be a blanket 'refuse everything' — only
    tokens older than it."""
    body = signup(client)
    client.cookies.clear()
    change(client, body["access_token"])
    client.cookies.clear()

    later = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": NEW_PASSWORD}
    ).json()["access_token"]

    claims = decode_access_token(later)
    db_session.expire_all()
    user = db_session.get(User, uuid.UUID(body["user"]["id"]))
    cutoff = user.sessions_valid_from.replace(tzinfo=datetime.timezone.utc)

    assert claims["iat"] >= cutoff.timestamp()
    assert client.get("/auth/me", headers=bearer(later)).status_code == 200


def test_another_users_sessions_are_left_alone(client):
    """The cutoff names one account. One person changing their password
    must not sign the rest of the shop out."""
    admin = signup(client)
    client.cookies.clear()

    staff = client.post(
        "/users",
        json={"email": "till@example.com", "password": "tillpassword1", "role": "staff"},
        headers=bearer(admin["access_token"]),
    )
    assert staff.status_code == 201, staff.text
    staff_token = client.post(
        "/auth/login",
        json={"email": "till@example.com", "password": "tillpassword1"},
    ).json()["access_token"]
    client.cookies.clear()

    change(client, admin["access_token"])
    client.cookies.clear()

    assert client.get("/auth/me", headers=bearer(staff_token)).status_code == 200
