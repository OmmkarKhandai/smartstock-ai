"""Shared pytest fixtures.

CRUD tests write real rows to the real Postgres database (there is no
mock). Each test runs inside a transaction that is rolled back
afterwards, so the database ends each test run exactly as it started.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.database import engine, get_db
from app.main import app

# Re-exported so the `depot` fixture is visible to every test module.
from tests.conftest_inventory import depot  # noqa: F401


@pytest.fixture()
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    session = sessionmaker(bind=connection)()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _unique_email(prefix: str) -> str:
    """Emails are unique per tenant; uuid4 keeps parallel tenants distinct."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture()
def make_tenant(client):
    """Create a tenant with its admin, returning helpers for that tenant.

    Most M3 tests need "a logged-in user in some tenant", and several
    need two separate tenants to prove they cannot see each other. This
    returns a dict with the tenant id, the admin's auth header, and a
    `login_as` callable for adding extra users in other roles.
    """

    def factory(
        name: str = "Acme Vending",
        password: str = "supersecret123",
        business_type: str = "vending_operator",
    ) -> dict:
        signup = client.post(
            "/auth/signup",
            json={
                "tenant_name": name,
                "business_type": business_type,
                "email": _unique_email("admin"),
                "password": password,
                "full_name": "Ada Admin",
            },
        )
        assert signup.status_code == 201, signup.text
        body = signup.json()
        admin_headers = {"Authorization": f"Bearer {body['access_token']}"}

        def add_user(role: str, active: bool = True) -> dict:
            """Create a user in this tenant and return its auth header."""
            email = _unique_email(role)
            created = client.post(
                "/users",
                json={"email": email, "password": password, "role": role},
                headers=admin_headers,
            )
            assert created.status_code == 201, created.text

            token = client.post(
                "/auth/login",
                json={
                    "email": email,
                    "password": password,
                    "tenant_id": body["user"]["tenant_id"],
                },
            ).json()["access_token"]
            return {
                "id": created.json()["id"],
                "email": email,
                "headers": {"Authorization": f"Bearer {token}"},
            }

        return {
            "tenant_id": body["user"]["tenant_id"],
            "admin_id": body["user"]["id"],
            "headers": admin_headers,
            "add_user": add_user,
        }

    return factory
