"""Tests for the browser session cookie and its CSRF defence."""

from app.core.config import settings

SIGNUP = {
    "tenant_name": "Cookie Co",
    "business_type": "kirana_store",
    "email": "cookie@example.com",
    "password": "supersecret123",
}


def signup(client):
    return client.post("/auth/signup", json=SIGNUP)


def csrf_of(client) -> str:
    return client.cookies.get(settings.csrf_cookie_name, "")


def set_cookie_for(response, name: str) -> str:
    """The Set-Cookie header for one cookie.

    Read from the header list rather than by joining and splitting on
    ", " — an Expires attribute contains a comma ("Expires=Wed, 09 Aug"),
    so splitting that way tears the header in half.
    """
    return next(
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{name}=")
    )


# --- the cookies themselves ---------------------------------------------


def test_signup_sets_a_session_cookie(client):
    response = signup(client)

    assert response.status_code == 201
    assert settings.session_cookie_name in response.cookies


def test_the_session_cookie_is_httponly(client):
    """The whole point: an injected script cannot read it."""
    header = set_cookie_for(signup(client), settings.session_cookie_name)

    assert "httponly" in header.lower()


def test_the_csrf_cookie_is_readable_by_script(client):
    """It has to be — the page reads it to echo it back in a header."""
    header = set_cookie_for(signup(client), settings.csrf_cookie_name)

    assert "httponly" not in header.lower()


def test_cookies_are_samesite_lax(client):
    """Withholds the cookie from cross-site POSTs before CSRF even runs."""
    response = signup(client)

    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        assert "samesite=lax" in set_cookie_for(response, name).lower()


def test_login_sets_the_cookies_too(client):
    signup(client)
    client.cookies.clear()

    response = client.post(
        "/auth/login",
        json={"email": SIGNUP["email"], "password": SIGNUP["password"]},
    )

    assert settings.session_cookie_name in response.cookies


def test_the_body_still_carries_the_token_for_machine_clients(client):
    """The simulator and ml job have no cookie jar."""
    body = signup(client).json()

    assert body["access_token"]


# --- authenticating with the cookie -------------------------------------


def test_the_cookie_alone_authenticates_a_read(client):
    signup(client)
    # No Authorization header — the client keeps the cookie from signup.
    response = client.get("/auth/me")

    assert response.status_code == 200
    assert response.json()["email"] == SIGNUP["email"]


def test_no_cookie_and_no_header_is_unauthorised(client):
    signup(client)
    client.cookies.clear()

    assert client.get("/auth/me").status_code == 401


def test_a_bearer_token_still_works(client):
    """Machine clients must not be broken by adding cookie support."""
    token = signup(client).json()["access_token"]
    client.cookies.clear()

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200


def test_the_header_wins_when_both_are_present(client):
    """A stale cookie must not override a deliberately attached token."""
    first = signup(client).json()
    # Second tenant, different user; its token goes in the header while
    # the first tenant's cookie is still in the jar.
    other = client.post(
        "/auth/signup",
        json={**SIGNUP, "tenant_name": "Other Co", "email": "other@example.com"},
    ).json()

    me = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {first['access_token']}"}
    ).json()

    assert me["id"] == first["user"]["id"]
    assert me["id"] != other["user"]["id"]


# --- CSRF ---------------------------------------------------------------


def test_a_cookie_write_without_the_csrf_header_is_refused(client):
    """The attack cookie auth introduces, closed in the same change."""
    signup(client)

    response = client.post("/sites", json={"name": "Forged"})

    assert response.status_code == 403
    assert "CSRF" in response.json()["detail"]


def test_a_cookie_write_with_the_csrf_header_succeeds(client):
    signup(client)

    response = client.post(
        "/sites",
        json={"name": "Legitimate"},
        headers={"X-CSRF-Token": csrf_of(client)},
    )

    assert response.status_code == 201


def test_a_wrong_csrf_token_is_refused(client):
    signup(client)

    response = client.post(
        "/sites",
        json={"name": "Forged"},
        headers={"X-CSRF-Token": "not-the-right-value"},
    )

    assert response.status_code == 403


def test_reads_need_no_csrf_token(client):
    """GET has no side effects, so there is nothing to forge."""
    signup(client)

    assert client.get("/sites").status_code == 200


def test_every_mutating_method_is_covered(client):
    signup(client)
    site = client.post(
        "/sites", json={"name": "S"}, headers={"X-CSRF-Token": csrf_of(client)}
    ).json()

    assert client.patch(f"/sites/{site['id']}", json={"name": "X"}).status_code == 403
    assert client.delete(f"/sites/{site['id']}").status_code == 403


def test_bearer_writes_need_no_csrf_token(client):
    """Nothing ambient about a header the caller attached deliberately."""
    token = signup(client).json()["access_token"]
    client.cookies.clear()

    response = client.post(
        "/sites", json={"name": "Machine"}, headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 201


# --- logout -------------------------------------------------------------


def test_logout_clears_the_cookies(client):
    signup(client)

    client.post("/auth/logout", headers={"X-CSRF-Token": csrf_of(client)})

    assert client.get("/auth/me").status_code == 401


def test_logout_revokes_the_token(client):
    """The point of M14. This test used to assert the opposite, because
    nothing recorded issued tokens and a copied one kept working until
    it expired — which is the worst moment for it, since someone logging
    out in a hurry is often doing it *because* they think it leaked."""
    token = signup(client).json()["access_token"]

    client.post("/auth/logout", headers={"X-CSRF-Token": csrf_of(client)})

    revoked = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert revoked.status_code == 401


def test_deactivating_a_user_does_take_effect_at_once(client, db_session):
    """The lever that does work immediately, because the user is
    re-read from the database on every request."""
    import uuid

    from app.features.users.models import User

    body = signup(client).json()
    user = db_session.get(User, uuid.UUID(body["user"]["id"]))
    user.is_active = False
    db_session.flush()

    assert client.get("/auth/me").status_code == 401
