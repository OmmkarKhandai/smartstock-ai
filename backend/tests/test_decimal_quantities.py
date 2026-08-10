"""Tests for fractional stock quantities.

The rest of the suite counts in whole numbers, so every one of those
tests passed unchanged when quantities were integers and passes again
now — which means none of them prove anything about decimals. These do.

Responses are parsed with `parse_float=Decimal` where exactness is the
point: Python's json turns 0.1 into a float, and asserting against a
float would be testing the assertion's arithmetic rather than the
server's.
"""

import json
from decimal import Decimal


def _quantities(response) -> list[Decimal]:
    return [row["quantity"] for row in json.loads(response.text, parse_float=Decimal)]


def test_a_sale_can_be_fractional(client, depot):
    """1.5 kg of dal leaving is an ordinary sale, not an error."""
    depot["transact"]("restock", 5, depot["shelf"])

    response = depot["transact"]("sale", -1.5, depot["shelf"])

    assert response.status_code == 201
    assert json.loads(response.text, parse_float=Decimal)["quantity"] == Decimal("-1.5")
    assert depot["stock_at"](depot["shelf"]) == 3.5


def test_repeated_fractional_sales_leave_no_residue(client, depot):
    """The test that would fail if any of this ran on floats.

    Ten sales of 0.1 kg from 1 kg is exactly zero in decimal. In binary
    floating point 0.1 is not representable, and the same ten
    subtractions leave about 1.4e-16 behind — a stock level that reads
    as empty, refuses to be sold from, and never equals the sum of its
    own transactions again.
    """
    depot["transact"]("restock", 1, depot["shelf"])
    for _ in range(10):
        assert depot["transact"]("sale", -0.1, depot["shelf"]).status_code == 201

    rows = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"], "include_empty": True},
        headers=depot["headers"],
    )
    assert _quantities(rows) == [Decimal(0)]


def test_the_invariant_holds_for_decimals(client, depot):
    """A position's level is the sum of its transactions — still."""
    for type_, quantity in [
        ("restock", 12.5),
        ("sale", -0.25),
        ("restock", 0.75),
        ("sale", -1.5),
        ("adjustment", -0.125),
    ]:
        assert depot["transact"](type_, quantity, depot["shelf"]).status_code == 201

    ledger = client.get(
        "/transactions",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    )
    rows = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    )

    ledger_total = sum(
        (t["quantity"] for t in json.loads(ledger.text, parse_float=Decimal)), Decimal(0)
    )
    assert ledger_total == Decimal("11.375")
    assert _quantities(rows) == [Decimal("11.375")]


def test_a_fractional_sale_cannot_go_below_zero(client, depot):
    depot["transact"]("restock", 2.5, depot["shelf"])

    response = depot["transact"]("sale", -2.75, depot["shelf"])

    assert response.status_code == 409
    # Formatted for a person: not "2.500 available, 2.750 requested".
    assert response.json()["detail"] == (
        "insufficient stock: 2.5 available, 2.75 requested"
    )
    assert depot["stock_at"](depot["shelf"]) == 2.5


def test_more_precision_than_the_column_holds_is_rejected(client, depot):
    """Postgres would round 0.0005 to 0.001 without saying so. Better to
    refuse it than to store a number the caller did not send."""
    response = depot["transact"]("restock", 0.0005, depot["shelf"])

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "quantity"]


def test_quantities_travel_as_json_numbers(client, depot):
    """Guards a deliberate choice in app/core/quantity.py.

    Pydantic's default is to serialise Decimal as a JSON *string*. That
    would silently break every client that does arithmetic — in
    JavaScript, 0 + "19.5" is "019.5".
    """
    depot["transact"]("restock", 19.5, depot["shelf"])

    raw = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).text

    assert '"quantity":19.5' in raw.replace(", ", ",")
    assert '"quantity":"19.5"' not in raw


def test_a_fractional_move_walks_batches_in_fefo_order(client, depot):
    """FEFO splits a decimal move the same way it splits a whole one."""
    older = depot["add_batch"](depot["product_id"], "LOT-OLD", "2026-01-01")
    newer = depot["add_batch"](depot["product_id"], "LOT-NEW", "2027-01-01")
    depot["transact"]("restock", 1.75, depot["shelf"], batch=older)
    depot["transact"]("restock", 3, depot["shelf"], batch=newer)

    moved = client.post(
        "/stock-movements",
        json={
            "from_position_id": depot["shelf"],
            "to_position_id": depot["backroom"],
            "product_id": depot["product_id"],
            "quantity": 2.5,
        },
        headers=depot["headers"],
    )
    assert moved.status_code == 201

    def by_batch(position: str) -> dict[str, Decimal]:
        rows = client.get(
            "/stock",
            params={"storage_position_id": position, "product_id": depot["product_id"]},
            headers=depot["headers"],
        )
        return {
            row["batch_id"]: row["quantity"]
            for row in json.loads(rows.text, parse_float=Decimal)
        }

    # The earliest-expiring batch is drained first: all 1.75 of it, then
    # 0.75 out of the newer one.
    assert by_batch(depot["shelf"]) == {newer: Decimal("2.25")}
    assert by_batch(depot["backroom"]) == {
        older: Decimal("1.75"),
        newer: Decimal("0.75"),
    }


def test_unmet_demand_can_be_fractional(client, depot):
    """A customer who wanted 2.5 kg and found none lost 2.5 kg, not 2."""
    response = client.post(
        "/unmet-demand",
        json={
            "machine_id": depot["machine_id"],
            "product_id": depot["product_id"],
            "units": 2.5,
        },
        headers=depot["headers"],
    )

    assert response.status_code == 201
    assert json.loads(response.text, parse_float=Decimal)["units"] == Decimal("2.5")


def test_a_physical_count_can_be_fractional(client, depot):
    """Counting a sack gives 12.4 kg. An integer column would make the
    observation itself a lie before anything compared against it."""
    depot["transact"]("restock", 15, depot["shelf"])

    check = client.post(
        "/stock-checks",
        json={
            "machine_id": depot["machine_id"],
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "source": "manual",
            "counted_units": 12.4,
        },
        headers=depot["headers"],
    )

    assert check.status_code == 201
    body = json.loads(check.text, parse_float=Decimal)
    assert body["counted_units"] == Decimal("12.4")
    assert body["expected_units"] == Decimal("15")
    assert body["discrepancy"] == Decimal("-2.6")

    # And it raised a discrepancy alert phrased for a person.
    alerts = client.get(
        "/alerts", params={"status": "open"}, headers=depot["headers"]
    ).json()
    assert any("2.6 units missing" in a["message"] for a in alerts)


def test_products_default_to_countable_items(client, depot):
    """Every product that predates this field was a countable item."""
    product = client.post(
        "/products", json={"sku": "CANS-1", "name": "Cola"}, headers=depot["headers"]
    ).json()

    assert product["unit"] == "each"
    assert product["sold_loose"] is False


def test_a_product_can_be_sold_loose_by_weight(client, depot):
    created = client.post(
        "/products",
        json={"sku": "RICE-LOOSE", "name": "Sona Masoori", "unit": "kg",
              "sold_loose": True},
        headers=depot["headers"],
    )

    assert created.status_code == 201
    assert created.json()["unit"] == "kg"
    assert created.json()["sold_loose"] is True


def test_an_unknown_unit_is_rejected(client, depot):
    response = client.post(
        "/products",
        json={"sku": "ODD-1", "name": "Odd", "unit": "furlong"},
        headers=depot["headers"],
    )

    assert response.status_code == 422
