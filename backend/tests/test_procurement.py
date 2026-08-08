"""Tests for suppliers and purchase orders."""

import pytest


@pytest.fixture()
def depot_with_supplier(client, depot):
    supplier_id = client.post(
        "/suppliers",
        json={"name": "Acme Drinks", "lead_time_days": 3},
        headers=depot["headers"],
    ).json()["id"]
    return {**depot, "supplier_id": supplier_id}


def order(client, d, lines=None, **overrides):
    # `lines if lines is not None`, not `lines or ...` — an empty list is
    # falsy, so `or` would quietly replace it with the default and the
    # "empty order is rejected" test would never send an empty order.
    if lines is None:
        lines = [{"product_id": d["product_id"], "quantity_ordered": 100}]
    payload = {
        "supplier_id": d["supplier_id"],
        "destination_position_id": d["backroom"],
        "lines": lines,
        **overrides,
    }
    return client.post("/purchase-orders", json=payload, headers=d["headers"])


# --- suppliers ----------------------------------------------------------


def test_create_and_read_a_supplier(client, depot):
    response = client.post(
        "/suppliers",
        json={"name": "Acme Drinks", "contact_email": "sales@example.com"},
        headers=depot["headers"],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Acme Drinks"
    assert body["is_active"] is True
    assert body["lead_time_days"] == 7


def test_duplicate_supplier_name_in_a_tenant_is_rejected(client, depot):
    client.post("/suppliers", json={"name": "Acme"}, headers=depot["headers"])

    second = client.post("/suppliers", json={"name": "Acme"}, headers=depot["headers"])

    assert second.status_code == 409


def test_the_same_supplier_name_is_fine_in_another_tenant(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    client.post("/suppliers", json={"name": "Acme"}, headers=depot["headers"])

    response = client.post("/suppliers", json={"name": "Acme"}, headers=other["headers"])

    assert response.status_code == 201


def test_staff_cannot_create_suppliers(client, depot):
    staff = depot["add_user"]("staff")

    response = client.post("/suppliers", json={"name": "Acme"}, headers=staff["headers"])

    assert response.status_code == 403


def test_a_supplier_with_orders_cannot_be_deleted(client, depot_with_supplier):
    """Deleting would orphan the order history."""
    d = depot_with_supplier
    order(client, d)

    response = client.delete(f"/suppliers/{d['supplier_id']}", headers=d["headers"])

    assert response.status_code == 409
    assert "deactivate" in response.json()["detail"]


def test_an_unused_supplier_can_be_deleted(client, depot_with_supplier):
    d = depot_with_supplier

    assert client.delete(
        f"/suppliers/{d['supplier_id']}", headers=d["headers"]
    ).status_code == 204


def test_another_tenants_supplier_is_invisible(client, make_tenant, depot_with_supplier):
    other = make_tenant("Beta Vending")

    assert client.get("/suppliers", headers=other["headers"]).json() == []


# --- creating orders ----------------------------------------------------


def test_create_a_purchase_order_with_lines(client, depot_with_supplier):
    response = order(client, depot_with_supplier)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "draft"
    assert len(body["lines"]) == 1
    assert body["lines"][0]["quantity_ordered"] == 100
    assert body["lines"][0]["quantity_received"] == 0


def test_an_order_needs_at_least_one_line(client, depot_with_supplier):
    assert order(client, depot_with_supplier, lines=[]).status_code == 422


def test_a_line_quantity_must_be_positive(client, depot_with_supplier):
    d = depot_with_supplier
    response = order(
        client, d, lines=[{"product_id": d["product_id"], "quantity_ordered": 0}]
    )

    assert response.status_code == 422


def test_the_same_product_twice_is_rejected(client, depot_with_supplier):
    """One line per product; a second is an edit to the first."""
    d = depot_with_supplier
    response = order(
        client,
        d,
        lines=[
            {"product_id": d["product_id"], "quantity_ordered": 10},
            {"product_id": d["product_id"], "quantity_ordered": 20},
        ],
    )

    assert response.status_code == 400
    assert "more than once" in response.json()["detail"]


def test_ordering_another_tenants_product_is_rejected(
    client, make_tenant, depot_with_supplier
):
    other = make_tenant("Beta Vending")
    foreign_product = client.post(
        "/products", json={"sku": "THEIRS", "name": "Theirs"}, headers=other["headers"]
    ).json()["id"]

    response = order(
        client,
        depot_with_supplier,
        lines=[{"product_id": foreign_product, "quantity_ordered": 5}],
    )

    assert response.status_code == 404


def test_an_inactive_supplier_cannot_be_ordered_from(client, depot_with_supplier):
    d = depot_with_supplier
    client.patch(
        f"/suppliers/{d['supplier_id']}", json={"is_active": False}, headers=d["headers"]
    )

    assert order(client, d).status_code == 400


# --- lifecycle ----------------------------------------------------------


def test_place_moves_a_draft_to_placed(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()

    response = client.post(
        f"/purchase-orders/{created['id']}/place", headers=d["headers"]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "placed"
    assert response.json()["placed_at"]


def test_a_placed_order_cannot_be_placed_again(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    again = client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    assert again.status_code == 409


def test_a_draft_cannot_be_received(client, depot_with_supplier):
    """Goods cannot arrive for an order nobody sent."""
    d = depot_with_supplier
    created = order(client, d).json()

    response = client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    assert response.status_code == 409


def test_receiving_books_stock_in(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    before = d["stock_at"](d["backroom"])

    response = client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "received"
    assert d["stock_at"](d["backroom"]) == before + 100


def test_receiving_writes_a_restock_transaction(client, depot_with_supplier):
    """Goods arriving go through the ledger like everything else."""
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    ledger = client.get(
        "/transactions", params={"type": "restock"}, headers=d["headers"]
    ).json()

    assert any(t["quantity"] == 100 for t in ledger)


def test_a_short_delivery_is_recorded_as_what_arrived(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    before = d["stock_at"](d["backroom"])

    response = client.post(
        f"/purchase-orders/{created['id']}/receive",
        json={"lines": [{"product_id": d["product_id"], "quantity_received": 60}]},
        headers=d["headers"],
    )

    assert response.json()["lines"][0]["quantity_received"] == 60
    assert response.json()["lines"][0]["quantity_ordered"] == 100
    assert d["stock_at"](d["backroom"]) == before + 60


def test_a_delivery_of_nothing_books_no_stock(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    before = d["stock_at"](d["backroom"])

    client.post(
        f"/purchase-orders/{created['id']}/receive",
        json={"lines": [{"product_id": d["product_id"], "quantity_received": 0}]},
        headers=d["headers"],
    )

    assert d["stock_at"](d["backroom"]) == before


def test_receiving_with_a_batch_keeps_expiry_tracking(client, depot_with_supplier):
    d = depot_with_supplier
    batch_id = d["add_batch"](d["product_id"], "PO-LOT", "2027-06-30")
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    client.post(
        f"/purchase-orders/{created['id']}/receive",
        json={"batch_id": batch_id},
        headers=d["headers"],
    )

    rows = client.get(
        "/stock",
        params={"storage_position_id": d["backroom"], "product_id": d["product_id"]},
        headers=d["headers"],
    ).json()
    assert any(row["batch_id"] == batch_id and row["quantity"] == 100 for row in rows)


def test_receiving_needs_somewhere_for_goods_to_land(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d, destination_position_id=None).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    response = client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    assert response.status_code == 400
    assert "arrive somewhere" in response.json()["detail"]


def test_a_receipt_line_for_a_product_not_on_the_order_is_rejected(
    client, depot_with_supplier
):
    d = depot_with_supplier
    other_product = d["add_product"]("WATER-500")
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    response = client.post(
        f"/purchase-orders/{created['id']}/receive",
        json={"lines": [{"product_id": other_product, "quantity_received": 5}]},
        headers=d["headers"],
    )

    assert response.status_code == 400


def test_a_received_order_cannot_be_cancelled(client, depot_with_supplier):
    """The goods are on the shelf; cancelling would be a lie."""
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    response = client.post(
        f"/purchase-orders/{created['id']}/cancel", headers=d["headers"]
    )

    assert response.status_code == 409


def test_a_placed_order_can_be_cancelled(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])

    response = client.post(
        f"/purchase-orders/{created['id']}/cancel", headers=d["headers"]
    )

    assert response.json()["status"] == "cancelled"


def test_a_cancelled_order_cannot_be_received(client, depot_with_supplier):
    d = depot_with_supplier
    created = order(client, d).json()
    client.post(f"/purchase-orders/{created['id']}/place", headers=d["headers"])
    client.post(f"/purchase-orders/{created['id']}/cancel", headers=d["headers"])

    response = client.post(
        f"/purchase-orders/{created['id']}/receive", json={}, headers=d["headers"]
    )

    assert response.status_code == 409


def test_status_cannot_be_set_directly(client, depot_with_supplier):
    """Transitions are endpoints because each one does something."""
    d = depot_with_supplier
    created = order(client, d).json()

    response = client.patch(
        f"/purchase-orders/{created['id']}",
        json={"status": "received"},
        headers=d["headers"],
    )

    assert response.status_code == 405


def test_orders_can_be_filtered_by_status(client, depot_with_supplier):
    d = depot_with_supplier
    first = order(client, d).json()
    order(client, d, lines=[{"product_id": d["add_product"]("X"), "quantity_ordered": 1}])
    client.post(f"/purchase-orders/{first['id']}/place", headers=d["headers"])

    placed = client.get(
        "/purchase-orders", params={"status": "placed"}, headers=d["headers"]
    ).json()

    assert [o["id"] for o in placed] == [first["id"]]


def test_another_tenants_order_is_invisible(client, make_tenant, depot_with_supplier):
    other = make_tenant("Beta Vending")
    created = order(client, depot_with_supplier).json()

    assert client.get("/purchase-orders", headers=other["headers"]).json() == []
    assert client.get(
        f"/purchase-orders/{created['id']}", headers=other["headers"]
    ).status_code == 404


def test_staff_cannot_place_orders(client, depot_with_supplier):
    d = depot_with_supplier
    staff = d["add_user"]("staff")
    created = order(client, d).json()

    response = client.post(
        f"/purchase-orders/{created['id']}/place", headers=staff["headers"]
    )

    assert response.status_code == 403


def test_procurement_requires_a_token(client):
    assert client.get("/suppliers").status_code == 401
    assert client.get("/purchase-orders").status_code == 401
