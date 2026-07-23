"""Tests for machine CRUD endpoints, nested under a tenant."""


def _create_tenant(client, name: str = "Test Tenant") -> str:
    return client.post("/tenants", json={"name": name}).json()["id"]


def _create_site(client, tenant_id: str, name: str = "Test Site") -> str:
    return client.post(f"/tenants/{tenant_id}/sites", json={"name": name}).json()["id"]


def test_create_and_get_machine(client):
    tenant_id = _create_tenant(client)
    site_id = _create_site(client, tenant_id)

    response = client.post(
        f"/tenants/{tenant_id}/machines",
        json={
            "site_id": site_id,
            "type": "vending_machine",
            "name": "VM-01",
            "config": {"slot_count": 40},
        },
    )
    assert response.status_code == 201
    created = response.json()
    assert created["type"] == "vending_machine"
    assert created["config"] == {"slot_count": 40}

    response = client.get(f"/tenants/{tenant_id}/machines/{created['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_list_machines_for_tenant(client):
    tenant_id = _create_tenant(client)
    site_id = _create_site(client, tenant_id)
    client.post(
        f"/tenants/{tenant_id}/machines",
        json={"site_id": site_id, "type": "smart_shelf", "name": "Shelf-01"},
    )
    client.post(
        f"/tenants/{tenant_id}/machines",
        json={"site_id": site_id, "type": "warehouse", "name": "WH-01"},
    )

    response = client.get(f"/tenants/{tenant_id}/machines")
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_update_machine(client):
    tenant_id = _create_tenant(client)
    site_id = _create_site(client, tenant_id)
    machine = client.post(
        f"/tenants/{tenant_id}/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "Old Name"},
    ).json()

    response = client.patch(
        f"/tenants/{tenant_id}/machines/{machine['id']}",
        json={"name": "New Name"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "New Name"


def test_delete_machine(client):
    tenant_id = _create_tenant(client)
    site_id = _create_site(client, tenant_id)
    machine = client.post(
        f"/tenants/{tenant_id}/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "Temp"},
    ).json()

    response = client.delete(f"/tenants/{tenant_id}/machines/{machine['id']}")
    assert response.status_code == 204

    response = client.get(f"/tenants/{tenant_id}/machines/{machine['id']}")
    assert response.status_code == 404


def test_create_machine_with_site_from_other_tenant_rejected(client):
    tenant_a = _create_tenant(client, "Tenant A")
    tenant_b = _create_tenant(client, "Tenant B")
    site_in_b = _create_site(client, tenant_b)

    response = client.post(
        f"/tenants/{tenant_a}/machines",
        json={"site_id": site_in_b, "type": "vending_machine", "name": "Cross-tenant"},
    )
    assert response.status_code == 400
