"""Tests for tenant CRUD endpoints."""


def test_create_and_get_tenant(client):
    response = client.post("/tenants", json={"name": "Acme Vending"})
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Acme Vending"
    assert "id" in created

    response = client.get(f"/tenants/{created['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_list_tenants(client):
    client.post("/tenants", json={"name": "Tenant A"})
    client.post("/tenants", json={"name": "Tenant B"})

    response = client.get("/tenants")
    assert response.status_code == 200
    names = [t["name"] for t in response.json()]
    assert "Tenant A" in names
    assert "Tenant B" in names


def test_update_tenant(client):
    created = client.post("/tenants", json={"name": "Old Name"}).json()

    response = client.patch(f"/tenants/{created['id']}", json={"name": "New Name"})
    assert response.status_code == 200
    assert response.json()["name"] == "New Name"


def test_delete_tenant(client):
    created = client.post("/tenants", json={"name": "Temp Tenant"}).json()

    response = client.delete(f"/tenants/{created['id']}")
    assert response.status_code == 204

    response = client.get(f"/tenants/{created['id']}")
    assert response.status_code == 404


def test_get_nonexistent_tenant_returns_404(client):
    response = client.get("/tenants/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
