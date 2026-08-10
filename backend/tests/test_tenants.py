"""Tests for the caller's own tenant.

M2's tenant CRUD is gone: tenants are created only by /auth/signup, and
the routes that read or listed *other* tenants were cross-tenant leaks
once real auth existed.
"""


def test_read_own_tenant(client, make_tenant):
    tenant = make_tenant("Acme Vending")

    response = client.get("/tenants/me", headers=tenant["headers"])

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Acme Vending"
    assert body["id"] == tenant["tenant_id"]


def test_reading_a_tenant_requires_a_token(client):
    assert client.get("/tenants/me").status_code == 401


def test_two_tenants_each_see_only_themselves(client, make_tenant):
    first = make_tenant("Acme Vending")
    second = make_tenant("Beta Vending")

    assert client.get("/tenants/me", headers=first["headers"]).json()["name"] == "Acme Vending"
    assert client.get("/tenants/me", headers=second["headers"]).json()["name"] == "Beta Vending"


def test_admin_can_rename_their_tenant(client, make_tenant):
    tenant = make_tenant("Old Name")

    response = client.patch(
        "/tenants/me", json={"name": "New Name"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["name"] == "New Name"


def test_staff_cannot_rename_the_tenant(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    response = client.patch(
        "/tenants/me", json={"name": "Hijacked"}, headers=staff["headers"]
    )

    assert response.status_code == 403


def test_business_type_is_stored_and_reported(client, make_tenant):
    """The signup answer survives to /tenants/me — that is what makes it
    usable for shaping the rest of the app."""
    tenant = make_tenant("Sharma Kirana", business_type="kirana_store")

    body = client.get("/tenants/me", headers=tenant["headers"]).json()

    assert body["business_type"] == "kirana_store"


def test_admin_can_change_the_business_type(client, make_tenant):
    """A shop that becomes a chain should not have to start over."""
    tenant = make_tenant("Growing Shop", business_type="kirana_store")

    response = client.patch(
        "/tenants/me", json={"business_type": "retail_chain"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["business_type"] == "retail_chain"
    # The name is untouched by a business-type-only patch.
    assert response.json()["name"] == "Growing Shop"


def test_staff_cannot_change_the_business_type(client, make_tenant):
    tenant = make_tenant(business_type="kirana_store")
    staff = tenant["add_user"]("staff")

    response = client.patch(
        "/tenants/me", json={"business_type": "pharmacy"}, headers=staff["headers"]
    )

    assert response.status_code == 403
    assert (
        client.get("/tenants/me", headers=tenant["headers"]).json()["business_type"]
        == "kirana_store"
    )


def test_the_old_cross_tenant_routes_are_gone(client, make_tenant):
    """POST /tenants and GET /tenants (list all) were removed in M3.

    Nothing is registered at the bare /tenants path any more — only
    /tenants/me — so these are unmatched paths (404) rather than a
    known path refusing the method (405).
    """
    tenant = make_tenant()

    assert client.post(
        "/tenants", json={"name": "Sneaky"}, headers=tenant["headers"]
    ).status_code == 404
    assert client.get("/tenants", headers=tenant["headers"]).status_code == 404
