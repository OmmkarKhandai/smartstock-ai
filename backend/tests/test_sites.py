"""Tests for site CRUD endpoints, nested under a tenant."""


def _create_tenant(client) -> str:
    return client.post("/tenants", json={"name": "Test Tenant"}).json()["id"]


def test_create_and_get_site(client):
    tenant_id = _create_tenant(client)

    response = client.post(
        f"/tenants/{tenant_id}/sites",
        json={"name": "Downtown Warehouse", "address": "123 Main St"},
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Downtown Warehouse"
    assert created["tenant_id"] == tenant_id

    response = client.get(f"/tenants/{tenant_id}/sites/{created['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_list_sites_for_tenant(client):
    tenant_id = _create_tenant(client)
    client.post(f"/tenants/{tenant_id}/sites", json={"name": "Site A"})
    client.post(f"/tenants/{tenant_id}/sites", json={"name": "Site B"})

    response = client.get(f"/tenants/{tenant_id}/sites")
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_update_site(client):
    tenant_id = _create_tenant(client)
    site = client.post(f"/tenants/{tenant_id}/sites", json={"name": "Old"}).json()

    response = client.patch(
        f"/tenants/{tenant_id}/sites/{site['id']}", json={"name": "New"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "New"


def test_delete_site(client):
    tenant_id = _create_tenant(client)
    site = client.post(f"/tenants/{tenant_id}/sites", json={"name": "Temp"}).json()

    response = client.delete(f"/tenants/{tenant_id}/sites/{site['id']}")
    assert response.status_code == 204

    response = client.get(f"/tenants/{tenant_id}/sites/{site['id']}")
    assert response.status_code == 404


def test_create_site_for_nonexistent_tenant_returns_404(client):
    response = client.post(
        "/tenants/00000000-0000-0000-0000-000000000000/sites",
        json={"name": "Orphan Site"},
    )
    assert response.status_code == 404
