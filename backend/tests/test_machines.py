"""Tests for machine CRUD, scoped to the caller's tenant by their token."""


def _create_site(client, headers, name: str = "Test Site") -> str:
    return client.post("/sites", json={"name": name}, headers=headers).json()["id"]


def test_every_machine_type_can_be_created(client, make_tenant):
    """A shop keeps stock on an aisle, at a counter and in a fridge.

    The frontend offers these per business type, so a value it offers
    and the API rejects would be a dead option in a dropdown.
    """
    tenant = make_tenant(business_type="kirana_store")
    site_id = _create_site(client, tenant["headers"], "Sharma Kirana")

    for kind in (
        "vending_machine",
        "smart_shelf",
        "warehouse",
        "store_section",
        "counter",
        "cold_storage",
    ):
        response = client.post(
            "/machines",
            json={"site_id": site_id, "type": kind, "name": f"unit-{kind}"},
            headers=tenant["headers"],
        )
        assert response.status_code == 201, response.text
        assert response.json()["type"] == kind


def test_tracking_mode_defaults_from_the_type(client, make_tenant):
    """A vending machine reports itself; a counter relies on a person."""
    tenant = make_tenant(business_type="kirana_store")
    site_id = _create_site(client, tenant["headers"])

    def created(kind: str) -> str:
        return client.post(
            "/machines",
            json={"site_id": site_id, "type": kind, "name": f"unit-{kind}"},
            headers=tenant["headers"],
        ).json()["tracking_mode"]

    assert created("vending_machine") == "reported"
    assert created("smart_shelf") == "reported"
    assert created("counter") == "manual"
    assert created("store_section") == "manual"
    assert created("cold_storage") == "manual"
    assert created("warehouse") == "manual"


def test_tracking_mode_can_be_set_explicitly(client, make_tenant):
    """One shop can have both, so the default has to be overridable."""
    tenant = make_tenant(business_type="kirana_store")
    site_id = _create_site(client, tenant["headers"])

    created = client.post(
        "/machines",
        json={
            "site_id": site_id,
            "type": "cold_storage",
            "name": "Smart fridge",
            "tracking_mode": "reported",
        },
        headers=tenant["headers"],
    )

    assert created.status_code == 201
    assert created.json()["tracking_mode"] == "reported"


def test_changing_the_type_does_not_overturn_the_tracking_mode(client, make_tenant):
    """An explicit choice outranks the default that would now apply."""
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])
    machine = client.post(
        "/machines",
        json={
            "site_id": site_id,
            "type": "counter",
            "name": "Till",
            "tracking_mode": "reported",
        },
        headers=tenant["headers"],
    ).json()

    updated = client.patch(
        f"/machines/{machine['id']}",
        json={"type": "store_section"},
        headers=tenant["headers"],
    )

    assert updated.status_code == 200
    assert updated.json()["type"] == "store_section"
    assert updated.json()["tracking_mode"] == "reported"


def test_tracking_mode_can_be_changed(client, make_tenant):
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])
    machine = client.post(
        "/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "VM-09"},
        headers=tenant["headers"],
    ).json()

    updated = client.patch(
        f"/machines/{machine['id']}",
        json={"tracking_mode": "manual"},
        headers=tenant["headers"],
    )

    assert updated.status_code == 200
    assert updated.json()["tracking_mode"] == "manual"


def test_unknown_machine_type_is_rejected(client, make_tenant):
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])

    response = client.post(
        "/machines",
        json={"site_id": site_id, "type": "teleporter", "name": "Nope"},
        headers=tenant["headers"],
    )

    assert response.status_code == 422


def test_create_and_get_machine(client, make_tenant):
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])

    response = client.post(
        "/machines",
        json={
            "site_id": site_id,
            "type": "vending_machine",
            "name": "VM-01",
            "config": {"slot_count": 40},
        },
        headers=tenant["headers"],
    )
    assert response.status_code == 201
    created = response.json()
    assert created["type"] == "vending_machine"
    assert created["config"] == {"slot_count": 40}
    assert created["tenant_id"] == tenant["tenant_id"]

    response = client.get(f"/machines/{created['id']}", headers=tenant["headers"])
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_list_machines_returns_only_your_tenants(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    site_id = _create_site(client, tenant["headers"])
    other_site_id = _create_site(client, other["headers"])

    client.post(
        "/machines",
        json={"site_id": site_id, "type": "smart_shelf", "name": "Shelf-01"},
        headers=tenant["headers"],
    )
    client.post(
        "/machines",
        json={"site_id": site_id, "type": "warehouse", "name": "WH-01"},
        headers=tenant["headers"],
    )
    client.post(
        "/machines",
        json={"site_id": other_site_id, "type": "warehouse", "name": "Not Yours"},
        headers=other["headers"],
    )

    response = client.get("/machines", headers=tenant["headers"])

    assert response.status_code == 200
    assert [m["name"] for m in response.json()] == ["Shelf-01", "WH-01"]


def test_update_machine(client, make_tenant):
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])
    machine = client.post(
        "/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "Old Name"},
        headers=tenant["headers"],
    ).json()

    response = client.patch(
        f"/machines/{machine['id']}", json={"name": "New Name"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["name"] == "New Name"


def test_delete_machine(client, make_tenant):
    tenant = make_tenant()
    site_id = _create_site(client, tenant["headers"])
    machine = client.post(
        "/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "Temp"},
        headers=tenant["headers"],
    ).json()

    assert client.delete(
        f"/machines/{machine['id']}", headers=tenant["headers"]
    ).status_code == 204
    assert client.get(
        f"/machines/{machine['id']}", headers=tenant["headers"]
    ).status_code == 404


def test_create_machine_with_site_from_other_tenant_rejected(client, make_tenant):
    """The check that no FK can express: site_id must be in *my* tenant."""
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    site_in_other = _create_site(client, other["headers"])

    response = client.post(
        "/machines",
        json={
            "site_id": site_in_other,
            "type": "vending_machine",
            "name": "Cross-tenant",
        },
        headers=tenant["headers"],
    )

    assert response.status_code == 400


def test_moving_a_machine_to_another_tenants_site_rejected(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    site_id = _create_site(client, tenant["headers"])
    site_in_other = _create_site(client, other["headers"])
    machine = client.post(
        "/machines",
        json={"site_id": site_id, "type": "vending_machine", "name": "VM-01"},
        headers=tenant["headers"],
    ).json()

    response = client.patch(
        f"/machines/{machine['id']}",
        json={"site_id": site_in_other},
        headers=tenant["headers"],
    )

    assert response.status_code == 400


def test_another_tenants_machine_is_invisible(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    other_site_id = _create_site(client, other["headers"])
    foreign = client.post(
        "/machines",
        json={"site_id": other_site_id, "type": "warehouse", "name": "Theirs"},
        headers=other["headers"],
    ).json()

    assert client.get(
        f"/machines/{foreign['id']}", headers=tenant["headers"]
    ).status_code == 404
    assert client.delete(
        f"/machines/{foreign['id']}", headers=tenant["headers"]
    ).status_code == 404


def test_machines_require_a_token(client):
    assert client.get("/machines").status_code == 401


def test_staff_can_read_machines_but_not_write_them(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")
    site_id = _create_site(client, tenant["headers"])

    assert client.get("/machines", headers=staff["headers"]).status_code == 200
    assert client.post(
        "/machines",
        json={"site_id": site_id, "type": "warehouse", "name": "Nope"},
        headers=staff["headers"],
    ).status_code == 403
