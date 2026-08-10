"""Tests for stock estimates (M11 step 4). See ADR-004."""

import json
from decimal import Decimal


def _post(client, depot, **overrides):
    payload = {
        "machine_id": depot["machine_id"],
        "storage_position_id": depot["shelf"],
        "product_id": depot["product_id"],
        "estimated_units": 8.5,
        "lower_units": 6.0,
        "upper_units": 11.0,
        "hours_since_basis": 26.5,
        "method": "seasonal",
    }
    payload.update(overrides)
    return client.post("/stock-estimates", json=payload, headers=depot["headers"])


def test_an_estimate_records_what_the_ledger_claimed(client, depot):
    """recorded_units is read by the server, never sent by the caller.

    A job that supplied both sides of the comparison could make them
    agree, which would make the disagreement worthless.
    """
    depot["transact"]("restock", 20, depot["shelf"])

    response = _post(client, depot, recorded_units=999)

    assert response.status_code == 201
    body = json.loads(response.text, parse_float=Decimal)
    assert body["estimated_units"] == Decimal("8.5")
    assert body["recorded_units"] == Decimal("20")


def test_an_estimate_never_changes_stock(client, depot):
    """The whole reason this is not a transaction. See ADR-004."""
    depot["transact"]("restock", 20, depot["shelf"])

    _post(client, depot)

    assert depot["stock_at"](depot["shelf"]) == 20
    ledger = client.get(
        "/transactions",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()
    assert len(ledger) == 1
    assert ledger[0]["type"] == "restock"


def test_an_interval_that_excludes_its_own_estimate_is_refused(client, depot):
    response = _post(client, depot, estimated_units=20, lower_units=1, upper_units=5)

    assert response.status_code == 400
    assert "interval" in response.json()["detail"]


def test_fractional_estimates_survive_the_round_trip(client, depot):
    """Rice is the point of this milestone."""
    depot["transact"]("restock", 12.5, depot["shelf"])

    response = _post(
        client, depot, estimated_units=7.25, lower_units=5.125, upper_units=9.5
    )

    body = json.loads(response.text, parse_float=Decimal)
    assert body["estimated_units"] == Decimal("7.25")
    assert body["lower_units"] == Decimal("5.125")


def test_estimates_are_scoped_to_the_tenant(client, depot, make_tenant):
    depot["transact"]("restock", 20, depot["shelf"])
    _post(client, depot)
    stranger = make_tenant("Someone Else")

    listed = client.get("/stock-estimates", headers=stranger["headers"])

    assert listed.status_code == 200
    assert listed.json() == []


def test_an_estimate_for_another_tenants_position_is_404(client, depot, make_tenant):
    stranger = make_tenant("Someone Else")
    site = client.post(
        "/sites", json={"name": "Theirs"}, headers=stranger["headers"]
    ).json()["id"]
    machine = client.post(
        "/machines",
        json={"site_id": site, "type": "counter", "name": "Their counter"},
        headers=stranger["headers"],
    ).json()["id"]

    response = _post(client, depot, machine_id=machine)

    assert response.status_code == 404


def test_estimates_come_back_newest_first(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])
    _post(client, depot, estimated_at="2026-08-01T09:00:00")
    _post(client, depot, estimated_at="2026-08-09T09:00:00")

    listed = client.get("/stock-estimates", headers=depot["headers"]).json()

    assert [row["estimated_at"] for row in listed] == [
        "2026-08-09T09:00:00",
        "2026-08-01T09:00:00",
    ]
