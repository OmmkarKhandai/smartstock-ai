"""Tests for batch (lot and expiry) tracking."""


def make_product(client, headers, sku="COLA-330"):
    return client.post(
        "/products", json={"sku": sku, "name": sku}, headers=headers
    ).json()["id"]


def test_create_and_get_batch(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])

    response = client.post(
        "/batches",
        json={
            "product_id": product_id,
            "batch_code": "LOT-A",
            "expiry_date": "2027-01-31",
        },
        headers=tenant["headers"],
    )

    assert response.status_code == 201
    created = response.json()
    assert created["batch_code"] == "LOT-A"
    assert created["expiry_date"] == "2027-01-31"
    assert created["tenant_id"] == tenant["tenant_id"]
    # received_at is server-defaulted, so it must come back populated.
    assert created["received_at"]


def test_expiry_is_optional(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])

    response = client.post(
        "/batches",
        json={"product_id": product_id, "batch_code": "NO-EXPIRY"},
        headers=tenant["headers"],
    )

    assert response.status_code == 201
    assert response.json()["expiry_date"] is None


def test_batch_for_another_tenants_product_is_rejected(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    foreign_product = make_product(client, other["headers"])

    response = client.post(
        "/batches",
        json={"product_id": foreign_product, "batch_code": "LOT-X"},
        headers=tenant["headers"],
    )

    assert response.status_code == 404


def test_batches_are_listed_earliest_expiry_first(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])
    for code, expiry in [
        ("LATE", "2028-01-01"),
        ("NONE", None),
        ("EARLY", "2026-09-01"),
    ]:
        client.post(
            "/batches",
            json={"product_id": product_id, "batch_code": code, "expiry_date": expiry},
            headers=tenant["headers"],
        )

    listed = client.get("/batches", headers=tenant["headers"]).json()

    # Undated batches sort last — "unknown" is not "urgent".
    assert [b["batch_code"] for b in listed] == ["EARLY", "LATE", "NONE"]


def test_filter_batches_by_product(client, make_tenant):
    tenant = make_tenant()
    cola = make_product(client, tenant["headers"], "COLA-330")
    water = make_product(client, tenant["headers"], "WATER-500")
    client.post(
        "/batches",
        json={"product_id": cola, "batch_code": "COLA-LOT"},
        headers=tenant["headers"],
    )
    client.post(
        "/batches",
        json={"product_id": water, "batch_code": "WATER-LOT"},
        headers=tenant["headers"],
    )

    listed = client.get(
        "/batches", params={"product_id": cola}, headers=tenant["headers"]
    ).json()

    assert [b["batch_code"] for b in listed] == ["COLA-LOT"]


def test_filter_batches_expiring_before_a_date(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])
    for code, expiry in [
        ("SOON", "2026-09-01"),
        ("LATER", "2028-01-01"),
        ("UNDATED", None),
    ]:
        client.post(
            "/batches",
            json={"product_id": product_id, "batch_code": code, "expiry_date": expiry},
            headers=tenant["headers"],
        )

    listed = client.get(
        "/batches", params={"expires_before": "2027-01-01"}, headers=tenant["headers"]
    ).json()

    # UNDATED must not appear: an unknown expiry is not an imminent one.
    assert [b["batch_code"] for b in listed] == ["SOON"]


def test_update_batch_expiry(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])
    batch = client.post(
        "/batches",
        json={"product_id": product_id, "batch_code": "LOT-A", "expiry_date": "2027-01-31"},
        headers=tenant["headers"],
    ).json()

    response = client.patch(
        f"/batches/{batch['id']}",
        json={"expiry_date": "2027-02-28"},
        headers=tenant["headers"],
    )

    assert response.status_code == 200
    assert response.json()["expiry_date"] == "2027-02-28"


def test_renaming_a_batch_leaves_its_expiry_alone(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])
    batch = client.post(
        "/batches",
        json={"product_id": product_id, "batch_code": "LOT-A", "expiry_date": "2027-01-31"},
        headers=tenant["headers"],
    ).json()

    response = client.patch(
        f"/batches/{batch['id']}", json={"batch_code": "LOT-A2"}, headers=tenant["headers"]
    )

    assert response.json()["expiry_date"] == "2027-01-31"


def test_delete_batch(client, make_tenant):
    tenant = make_tenant()
    product_id = make_product(client, tenant["headers"])
    batch = client.post(
        "/batches",
        json={"product_id": product_id, "batch_code": "TEMP"},
        headers=tenant["headers"],
    ).json()

    assert client.delete(
        f"/batches/{batch['id']}", headers=tenant["headers"]
    ).status_code == 204
    assert client.get(
        f"/batches/{batch['id']}", headers=tenant["headers"]
    ).status_code == 404


def test_another_tenants_batch_is_invisible(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    foreign_product = make_product(client, other["headers"])
    foreign_batch = client.post(
        "/batches",
        json={"product_id": foreign_product, "batch_code": "THEIRS"},
        headers=other["headers"],
    ).json()

    assert client.get(
        f"/batches/{foreign_batch['id']}", headers=tenant["headers"]
    ).status_code == 404
    assert client.get("/batches", headers=tenant["headers"]).json() == []


def test_staff_can_read_batches_but_not_write_them(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")
    product_id = make_product(client, tenant["headers"])

    assert client.get("/batches", headers=staff["headers"]).status_code == 200
    assert client.post(
        "/batches",
        json={"product_id": product_id, "batch_code": "NOPE"},
        headers=staff["headers"],
    ).status_code == 403


def test_batches_require_a_token(client):
    assert client.get("/batches").status_code == 401
