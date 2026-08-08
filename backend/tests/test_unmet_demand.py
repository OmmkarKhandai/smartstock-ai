"""Tests for recording demand that could not be served."""

import datetime


def report(client, depot, units=3, who=None, **extra):
    return client.post(
        "/unmet-demand",
        json={
            "machine_id": depot["machine_id"],
            "product_id": depot["product_id"],
            "units": units,
            **extra,
        },
        headers=who or depot["headers"],
    )


def test_record_unmet_demand(client, depot):
    response = report(client, depot, units=4)

    assert response.status_code == 201
    body = response.json()
    assert body["units"] == 4
    assert body["tenant_id"] == depot["tenant_id"]
    assert body["occurred_at"]


def test_it_records_no_stock_movement(client, depot):
    """A lost sale moves nothing — that is why it is not a transaction."""
    depot["transact"]("restock", 10, depot["shelf"])

    report(client, depot, units=5)

    assert depot["stock_at"](depot["shelf"]) == 10
    ledger = client.get("/transactions", headers=depot["headers"]).json()
    assert [t["type"] for t in ledger] == ["restock"]


def test_the_position_is_optional(client, depot):
    """A machine may know only that it could not serve a product."""
    response = report(client, depot)

    assert response.status_code == 201
    assert response.json()["storage_position_id"] is None


def test_a_position_can_be_given(client, depot):
    response = report(client, depot, storage_position_id=depot["shelf"])

    assert response.status_code == 201
    assert response.json()["storage_position_id"] == depot["shelf"]


def test_a_position_on_another_machine_is_rejected(client, depot):
    other_machine = client.post(
        "/machines",
        json={"site_id": depot["site_id"], "type": "vending_machine", "name": "VM-9"},
        headers=depot["headers"],
    ).json()["id"]

    response = client.post(
        "/unmet-demand",
        json={
            "machine_id": other_machine,
            "product_id": depot["product_id"],
            "units": 2,
            "storage_position_id": depot["shelf"],
        },
        headers=depot["headers"],
    )

    assert response.status_code == 400


def test_zero_or_negative_units_are_rejected(client, depot):
    """Nothing unserved is not an event."""
    assert report(client, depot, units=0).status_code == 422
    assert report(client, depot, units=-1).status_code == 422


def test_an_event_can_be_backdated(client, depot):
    yesterday = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    ).isoformat()

    body = report(client, depot, occurred_at=yesterday).json()

    assert body["occurred_at"].startswith(yesterday[:16])
    assert body["occurred_at"] != body["created_at"]


def test_events_come_back_newest_first(client, depot):
    now = datetime.datetime.now(datetime.timezone.utc)
    for hours, units in [(-3, 1), (-1, 3), (-2, 2)]:
        report(
            client,
            depot,
            units=units,
            occurred_at=(now + datetime.timedelta(hours=hours)).isoformat(),
        )

    listed = client.get("/unmet-demand", headers=depot["headers"]).json()

    assert [row["units"] for row in listed] == [3, 2, 1]


def test_events_can_be_filtered_by_window(client, depot):
    now = datetime.datetime.now(datetime.timezone.utc)
    report(
        client, depot, units=9,
        occurred_at=(now - datetime.timedelta(days=10)).isoformat(),
    )
    report(client, depot, units=2, occurred_at=(now - datetime.timedelta(hours=1)).isoformat())

    recent = client.get(
        "/unmet-demand",
        params={"since": (now - datetime.timedelta(days=2)).isoformat()},
        headers=depot["headers"],
    ).json()

    assert [row["units"] for row in recent] == [2]


def test_staff_may_report_it(client, depot):
    """Noticing a selection that could not be dispensed is floor work."""
    staff = depot["add_user"]("staff")

    assert report(client, depot, who=staff["headers"]).status_code == 201


def test_another_tenants_machine_is_rejected(client, make_tenant, depot):
    other = make_tenant("Beta Vending")

    assert report(client, depot, who=other["headers"]).status_code == 404


def test_another_tenants_events_are_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    report(client, depot)

    assert client.get("/unmet-demand", headers=other["headers"]).json() == []


def test_events_are_insert_only(client, depot):
    created = report(client, depot).json()

    assert client.patch(
        f"/unmet-demand/{created['id']}", json={"units": 99}, headers=depot["headers"]
    ).status_code == 404
    assert client.delete(
        f"/unmet-demand/{created['id']}", headers=depot["headers"]
    ).status_code == 404


def test_it_requires_a_token(client):
    assert client.get("/unmet-demand").status_code == 401
