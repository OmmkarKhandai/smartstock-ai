"""Tests for site CRUD, scoped to the caller's tenant by their token."""


def test_create_and_get_site(client, make_tenant):
    tenant = make_tenant()

    response = client.post(
        "/sites",
        json={"name": "Downtown Warehouse", "address": "123 Main St"},
        headers=tenant["headers"],
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Downtown Warehouse"
    assert created["tenant_id"] == tenant["tenant_id"]

    response = client.get(f"/sites/{created['id']}", headers=tenant["headers"])
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_list_sites_returns_only_your_tenants(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    client.post("/sites", json={"name": "Site A"}, headers=tenant["headers"])
    client.post("/sites", json={"name": "Site B"}, headers=tenant["headers"])
    client.post("/sites", json={"name": "Not Yours"}, headers=other["headers"])

    response = client.get("/sites", headers=tenant["headers"])

    assert response.status_code == 200
    assert [s["name"] for s in response.json()] == ["Site A", "Site B"]


def test_update_site(client, make_tenant):
    tenant = make_tenant()
    site = client.post("/sites", json={"name": "Old"}, headers=tenant["headers"]).json()

    response = client.patch(
        f"/sites/{site['id']}", json={"name": "New"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["name"] == "New"


def test_delete_site(client, make_tenant):
    tenant = make_tenant()
    site = client.post("/sites", json={"name": "Temp"}, headers=tenant["headers"]).json()

    assert client.delete(f"/sites/{site['id']}", headers=tenant["headers"]).status_code == 204
    assert client.get(f"/sites/{site['id']}", headers=tenant["headers"]).status_code == 404


def test_another_tenants_site_is_invisible(client, make_tenant):
    """Replaces M2's "nonexistent tenant" test — the tenant can no longer
    be named in the URL, so the equivalent leak is reaching a foreign id."""
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    foreign = client.post(
        "/sites", json={"name": "Theirs"}, headers=other["headers"]
    ).json()

    assert client.get(f"/sites/{foreign['id']}", headers=tenant["headers"]).status_code == 404
    assert client.patch(
        f"/sites/{foreign['id']}", json={"name": "Hijacked"}, headers=tenant["headers"]
    ).status_code == 404
    assert client.delete(
        f"/sites/{foreign['id']}", headers=tenant["headers"]
    ).status_code == 404


def test_sites_require_a_token(client):
    assert client.get("/sites").status_code == 401
    assert client.post("/sites", json={"name": "Anon"}).status_code == 401


def test_staff_can_read_sites_but_not_write_them(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")
    site = client.post("/sites", json={"name": "A"}, headers=tenant["headers"]).json()

    assert client.get("/sites", headers=staff["headers"]).status_code == 200
    assert client.post(
        "/sites", json={"name": "B"}, headers=staff["headers"]
    ).status_code == 403
    assert client.delete(f"/sites/{site['id']}", headers=staff["headers"]).status_code == 403


def test_manager_can_write_sites(client, make_tenant):
    tenant = make_tenant()
    manager = tenant["add_user"]("manager")

    response = client.post("/sites", json={"name": "Managed"}, headers=manager["headers"])

    assert response.status_code == 201
