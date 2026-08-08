"""Tests for the product catalogue."""

COLA = {"sku": "COLA-330", "name": "Cola 330ml", "barcode": "5012345678900"}


def test_create_and_get_product(client, make_tenant):
    tenant = make_tenant()

    response = client.post("/products", json=COLA, headers=tenant["headers"])
    assert response.status_code == 201
    created = response.json()
    assert created["sku"] == "COLA-330"
    assert created["tenant_id"] == tenant["tenant_id"]

    fetched = client.get(f"/products/{created['id']}", headers=tenant["headers"])
    assert fetched.status_code == 200
    assert fetched.json()["id"] == created["id"]


def test_barcode_is_optional(client, make_tenant):
    tenant = make_tenant()

    response = client.post(
        "/products", json={"sku": "NOBAR-1", "name": "No barcode"}, headers=tenant["headers"]
    )

    assert response.status_code == 201
    assert response.json()["barcode"] is None


def test_many_products_may_have_no_barcode(client, make_tenant):
    """Postgres treats nulls as distinct, so absent barcodes never clash."""
    tenant = make_tenant()

    first = client.post(
        "/products", json={"sku": "A", "name": "A"}, headers=tenant["headers"]
    )
    second = client.post(
        "/products", json={"sku": "B", "name": "B"}, headers=tenant["headers"]
    )

    assert first.status_code == 201
    assert second.status_code == 201


def test_duplicate_sku_in_the_same_tenant_is_rejected(client, make_tenant):
    tenant = make_tenant()
    client.post("/products", json=COLA, headers=tenant["headers"])

    response = client.post(
        "/products",
        json={"sku": "COLA-330", "name": "Different name"},
        headers=tenant["headers"],
    )

    assert response.status_code == 409
    assert "sku" in response.json()["detail"]


def test_duplicate_barcode_in_the_same_tenant_is_rejected(client, make_tenant):
    tenant = make_tenant()
    client.post("/products", json=COLA, headers=tenant["headers"])

    response = client.post(
        "/products",
        json={"sku": "OTHER", "name": "Other", "barcode": COLA["barcode"]},
        headers=tenant["headers"],
    )

    assert response.status_code == 409
    assert "barcode" in response.json()["detail"]


def test_the_same_sku_is_allowed_in_a_different_tenant(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")

    assert client.post("/products", json=COLA, headers=tenant["headers"]).status_code == 201
    assert client.post("/products", json=COLA, headers=other["headers"]).status_code == 201


def test_update_product_keeping_its_own_sku(client, make_tenant):
    """Saving without changing the sku must not collide with itself."""
    tenant = make_tenant()
    product = client.post("/products", json=COLA, headers=tenant["headers"]).json()

    response = client.patch(
        f"/products/{product['id']}",
        json={"sku": COLA["sku"], "name": "Cola 330ml (new label)"},
        headers=tenant["headers"],
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Cola 330ml (new label)"


def test_update_to_another_products_sku_is_rejected(client, make_tenant):
    tenant = make_tenant()
    client.post("/products", json=COLA, headers=tenant["headers"])
    other = client.post(
        "/products", json={"sku": "WATER-500", "name": "Water"}, headers=tenant["headers"]
    ).json()

    response = client.patch(
        f"/products/{other['id']}", json={"sku": "COLA-330"}, headers=tenant["headers"]
    )

    assert response.status_code == 409


def test_barcode_can_be_cleared(client, make_tenant):
    tenant = make_tenant()
    product = client.post("/products", json=COLA, headers=tenant["headers"]).json()

    response = client.patch(
        f"/products/{product['id']}", json={"barcode": None}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["barcode"] is None


def test_omitting_barcode_leaves_it_untouched(client, make_tenant):
    """"not provided" and "set to null" both arrive as None — they differ."""
    tenant = make_tenant()
    product = client.post("/products", json=COLA, headers=tenant["headers"]).json()

    response = client.patch(
        f"/products/{product['id']}", json={"name": "Renamed"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["barcode"] == COLA["barcode"]


def test_delete_product(client, make_tenant):
    tenant = make_tenant()
    product = client.post("/products", json=COLA, headers=tenant["headers"]).json()

    assert client.delete(
        f"/products/{product['id']}", headers=tenant["headers"]
    ).status_code == 204
    assert client.get(
        f"/products/{product['id']}", headers=tenant["headers"]
    ).status_code == 404


def test_another_tenants_product_is_invisible(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    foreign = client.post("/products", json=COLA, headers=other["headers"]).json()

    assert client.get(
        f"/products/{foreign['id']}", headers=tenant["headers"]
    ).status_code == 404
    assert client.get("/products", headers=tenant["headers"]).json() == []


def test_products_require_a_token(client):
    assert client.get("/products").status_code == 401
    assert client.post("/products", json=COLA).status_code == 401


def test_staff_can_read_products_but_not_write_them(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    assert client.get("/products", headers=staff["headers"]).status_code == 200
    assert client.post("/products", json=COLA, headers=staff["headers"]).status_code == 403
