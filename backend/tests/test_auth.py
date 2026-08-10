"""Tests for signup, login, and /auth/me."""

import uuid

SIGNUP = {
    "tenant_name": "Acme Vending",
    "business_type": "vending_operator",
    "email": "admin@example.com",
    "password": "supersecret123",
    "full_name": "Ada Admin",
}


def signup(client, **overrides):
    return client.post("/auth/signup", json={**SIGNUP, **overrides})


def test_signup_requires_a_business_type(client):
    """Not defaulted on purpose: guessing it would shape the whole app
    around an answer nobody gave."""
    payload = {k: v for k, v in SIGNUP.items() if k != "business_type"}

    response = client.post("/auth/signup", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "business_type"]


def test_signup_rejects_an_unknown_business_type(client):
    assert signup(client, business_type="spaceship").status_code == 422


def test_signup_accepts_every_offered_business_type(client):
    """Each option in the list has to actually work — a value the form
    offers and the API rejects is worse than not offering it."""
    for index, kind in enumerate(
        [
            "vending_operator",
            "kirana_store",
            "retail_chain",
            "pharmacy",
            "restaurant",
            "warehouse_operator",
            "other",
        ]
    ):
        response = signup(
            client, business_type=kind, email=f"owner-{index}@example.com"
        )
        assert response.status_code == 201, response.text


def test_signup_creates_tenant_and_admin(client):
    response = signup(client)
    assert response.status_code == 201

    body = response.json()
    assert body["user"]["email"] == SIGNUP["email"]
    assert body["user"]["role"] == "admin"
    assert body["user"]["is_active"] is True
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    # The new tenant exists and the user belongs to it.
    uuid.UUID(body["user"]["tenant_id"])


def test_signup_never_returns_the_password(client):
    body = signup(client).json()
    assert "password" not in body["user"]
    assert "hashed_password" not in body["user"]


def test_signup_rejects_a_short_password(client):
    assert signup(client, password="short").status_code == 422


def test_signup_rejects_a_malformed_email(client):
    assert signup(client, email="not-an-email").status_code == 422


def test_login_returns_a_token(client):
    signup(client)
    response = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    )

    assert response.status_code == 200
    assert response.json()["access_token"]


def test_login_rejects_a_wrong_password(client):
    signup(client)
    response = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": "wrongpassword"}
    )

    assert response.status_code == 401


def test_login_rejects_an_unknown_email(client):
    response = client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "supersecret123"}
    )

    assert response.status_code == 401


def test_login_error_does_not_reveal_whether_the_email_exists(client):
    signup(client)
    wrong_password = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": "wrongpassword"}
    )
    unknown_email = client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "wrongpassword"}
    )

    assert wrong_password.json()["detail"] == unknown_email.json()["detail"]


def test_login_needs_a_tenant_when_the_email_spans_two_tenants(client):
    """Emails are unique per tenant, so the same address can exist twice."""
    first = signup(client).json()
    signup(client, tenant_name="Beta Vending")

    ambiguous = client.post(
        "/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    )
    assert ambiguous.status_code == 409

    disambiguated = client.post(
        "/auth/login",
        json={
            "email": SIGNUP["email"],
            "password": SIGNUP["password"],
            "tenant_id": first["user"]["tenant_id"],
        },
    )
    assert disambiguated.status_code == 200


def test_me_returns_the_logged_in_user(client):
    token = signup(client).json()["access_token"]

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["email"] == SIGNUP["email"]


def test_me_requires_a_token(client):
    assert client.get("/auth/me").status_code == 401


def test_me_rejects_a_garbage_token(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer nonsense"})
    assert response.status_code == 401


def test_deactivated_user_is_rejected_even_with_a_valid_token(client, db_session):
    """The user is re-loaded per request, so deactivation takes effect at once."""
    from app.features.users.models import User

    body = signup(client).json()
    token = body["access_token"]

    user = db_session.get(User, uuid.UUID(body["user"]["id"]))
    user.is_active = False
    db_session.flush()

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
