"""Tests for prices and currency (M12 step 1).

The theme running through these: **an unpriced product is not a free
one**. Every place that could quietly turn "nobody has said" into 0.00
is a place a takings report would later be wrong without looking wrong.
"""

import json
from decimal import Decimal


def _product(client, depot, **overrides):
    payload = {"sku": "RICE-25", "name": "Sona Masoori"}
    payload.update(overrides)
    return client.post("/products", json=payload, headers=depot["headers"])


def test_a_product_starts_unpriced_not_free(client, depot):
    body = _product(client, depot).json()

    assert body["sale_price"] is None


def test_a_price_survives_the_round_trip(client, depot):
    body = _product(client, depot, sale_price=58.50).json()

    assert json.loads(
        json.dumps(body), parse_float=Decimal
    )["sale_price"] == Decimal("58.5")


def test_a_price_can_be_set_later_and_cleared(client, depot):
    product = _product(client, depot).json()

    priced = client.patch(
        f"/products/{product['id']}",
        json={"sale_price": 60},
        headers=depot["headers"],
    )
    assert priced.json()["sale_price"] == 60

    # Explicit null means "unprice it", which is different from omitting
    # the field, and different again from setting it to zero.
    cleared = client.patch(
        f"/products/{product['id']}",
        json={"sale_price": None},
        headers=depot["headers"],
    )
    assert cleared.json()["sale_price"] is None


def test_editing_something_else_leaves_the_price_alone(client, depot):
    product = _product(client, depot, sale_price=58.50).json()

    renamed = client.patch(
        f"/products/{product['id']}",
        json={"name": "Sona Masoori 25kg"},
        headers=depot["headers"],
    )

    assert renamed.json()["sale_price"] == 58.5


def test_half_paise_are_refused_not_rounded(client, depot):
    """Postgres would round 58.505 to 58.51 silently. Better to refuse
    than to store a number the shopkeeper did not type."""
    response = _product(client, depot, sale_price=58.505)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "sale_price"]


def test_a_negative_price_is_refused(client, depot):
    """A refund is a negative quantity, never a negative price."""
    assert _product(client, depot, sale_price=-1).status_code == 422


def test_staff_cannot_set_a_price(client, depot):
    """Pricing is not floor work — the same reason STAFF cannot record
    an adjustment. Products were already manager-only, so this is a
    regression test for that, not a new rule."""
    staff = depot["add_user"]("staff")

    response = client.post(
        "/products",
        json={"sku": "X-1", "name": "X", "sale_price": 10},
        headers=staff["headers"],
    )

    assert response.status_code == 403


def test_cost_lives_on_the_batch_not_the_product(client, depot):
    """The same rice costs differently in different weeks, and a batch
    is a delivery with an invoice."""
    cheap = client.post(
        "/batches",
        json={
            "product_id": depot["product_id"],
            "batch_code": "LOT-JAN",
            "unit_cost": 42.00,
        },
        headers=depot["headers"],
    ).json()
    dear = client.post(
        "/batches",
        json={
            "product_id": depot["product_id"],
            "batch_code": "LOT-FEB",
            "unit_cost": 47.25,
        },
        headers=depot["headers"],
    ).json()

    assert cheap["unit_cost"] == 42.0
    assert dear["unit_cost"] == 47.25


def test_a_batch_can_arrive_before_anyone_types_the_invoice(client, depot):
    batch = client.post(
        "/batches",
        json={"product_id": depot["product_id"], "batch_code": "LOT-UNKNOWN"},
        headers=depot["headers"],
    ).json()

    assert batch["unit_cost"] is None


def test_a_tenant_gets_rupees_by_default(client, depot):
    body = client.get("/tenants/me", headers=depot["headers"]).json()

    assert body["currency"] == "INR"


def test_an_admin_can_change_the_currency(client, depot):
    response = client.patch(
        "/tenants/me", json={"currency": "USD"}, headers=depot["headers"]
    )

    assert response.status_code == 200
    assert response.json()["currency"] == "USD"


def test_a_currency_must_be_a_three_letter_code(client, depot):
    """Validated so a tenant cannot end up with "Rs" in one place and
    "INR" in another."""
    assert client.patch(
        "/tenants/me", json={"currency": "Rupees"}, headers=depot["headers"]
    ).status_code == 422
    assert client.patch(
        "/tenants/me", json={"currency": "inr"}, headers=depot["headers"]
    ).status_code == 422


def test_staff_cannot_change_the_currency(client, depot):
    staff = depot["add_user"]("staff")

    response = client.patch(
        "/tenants/me", json={"currency": "USD"}, headers=staff["headers"]
    )

    assert response.status_code == 403


def test_money_travels_as_a_json_number(client, depot):
    """Same deliberate choice as quantities. Pydantic's default would
    make this a string and break arithmetic in every client."""
    _product(client, depot, sale_price=58.50)

    raw = client.get("/products", headers=depot["headers"]).text

    assert '"sale_price":58.5' in raw.replace(", ", ",")
    assert '"sale_price":"58.5"' not in raw
