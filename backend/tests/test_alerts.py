"""Tests for alerts."""


LOW_STOCK = {
    "alert_type": "low_stock_forecast",
    "severity": "warning",
    "message": "VM-01 forecast to run out of COLA-330 in about 6 hours",
}


def raise_alert(client, depot, overrides=None, who=None):
    return client.post(
        "/alerts",
        json={**LOW_STOCK, **(overrides or {})},
        headers=who or depot["headers"],
    )


def test_create_and_read_an_alert(client, depot):
    response = raise_alert(client, depot)

    assert response.status_code == 201
    body = response.json()
    assert body["alert_type"] == "low_stock_forecast"
    assert body["status"] == "open"
    assert body["machine_id"] is None
    assert body["tenant_id"] == depot["tenant_id"]


def test_an_alert_can_name_a_machine(client, depot):
    response = raise_alert(client, depot, {"machine_id": depot["machine_id"]})

    assert response.status_code == 201
    assert response.json()["machine_id"] == depot["machine_id"]


def test_an_alert_naming_another_tenants_machine_is_rejected(
    client, make_tenant, depot
):
    other = make_tenant("Beta Vending")

    response = raise_alert(
        client, depot, {"machine_id": depot["machine_id"]}, who=other["headers"]
    )

    assert response.status_code == 404


def test_alerts_start_open(client, depot):
    assert raise_alert(client, depot).json()["status"] == "open"


def test_an_alert_can_be_acknowledged_then_resolved(client, depot):
    alert = raise_alert(client, depot).json()

    acknowledged = client.patch(
        f"/alerts/{alert['id']}",
        json={"status": "acknowledged"},
        headers=depot["headers"],
    )
    resolved = client.patch(
        f"/alerts/{alert['id']}", json={"status": "resolved"}, headers=depot["headers"]
    )

    assert acknowledged.json()["status"] == "acknowledged"
    assert resolved.json()["status"] == "resolved"


def test_staff_may_resolve_an_alert(client, depot):
    """The person who refilled the machine should be able to close it."""
    staff = depot["add_user"]("staff")
    alert = raise_alert(client, depot).json()

    response = client.patch(
        f"/alerts/{alert['id']}", json={"status": "resolved"}, headers=staff["headers"]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "resolved"


def test_staff_may_not_change_what_an_alert_claims(client, depot):
    staff = depot["add_user"]("staff")
    alert = raise_alert(client, depot).json()

    severity = client.patch(
        f"/alerts/{alert['id']}", json={"severity": "info"}, headers=staff["headers"]
    )
    message = client.patch(
        f"/alerts/{alert['id']}", json={"message": "nothing to see"},
        headers=staff["headers"],
    )

    assert severity.status_code == 403
    assert message.status_code == 403


def test_manager_may_change_severity(client, depot):
    manager = depot["add_user"]("manager")
    alert = raise_alert(client, depot).json()

    response = client.patch(
        f"/alerts/{alert['id']}", json={"severity": "critical"},
        headers=manager["headers"],
    )

    assert response.status_code == 200
    assert response.json()["severity"] == "critical"


def test_staff_may_not_raise_alerts(client, depot):
    staff = depot["add_user"]("staff")

    assert raise_alert(client, depot, who=staff["headers"]).status_code == 403


def test_filter_by_status(client, depot):
    first = raise_alert(client, depot).json()
    raise_alert(client, depot, {"message": "still open"})
    client.patch(
        f"/alerts/{first['id']}", json={"status": "resolved"}, headers=depot["headers"]
    )

    open_alerts = client.get(
        "/alerts", params={"status": "open"}, headers=depot["headers"]
    ).json()

    assert [a["message"] for a in open_alerts] == ["still open"]


def test_filter_by_type_and_machine(client, depot):
    """The query a job makes before raising a duplicate."""
    raise_alert(client, depot, {"machine_id": depot["machine_id"]})
    raise_alert(client, depot, {"alert_type": "sensor_anomaly"})

    matching = client.get(
        "/alerts",
        params={
            "status": "open",
            "alert_type": "low_stock_forecast",
            "machine_id": depot["machine_id"],
        },
        headers=depot["headers"],
    ).json()

    assert len(matching) == 1


def test_filter_by_severity(client, depot):
    raise_alert(client, depot, {"severity": "critical"})
    raise_alert(client, depot, {"severity": "info"})

    critical = client.get(
        "/alerts", params={"severity": "critical"}, headers=depot["headers"]
    ).json()

    assert [a["severity"] for a in critical] == ["critical"]


def test_an_invalid_severity_is_rejected(client, depot):
    assert raise_alert(client, depot, {"severity": "catastrophic"}).status_code == 422


def test_another_tenants_alerts_are_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    alert = raise_alert(client, depot).json()

    assert client.get("/alerts", headers=other["headers"]).json() == []
    assert client.get(
        f"/alerts/{alert['id']}", headers=other["headers"]
    ).status_code == 404


def test_alerts_require_a_token(client):
    assert client.get("/alerts").status_code == 401
    assert client.post("/alerts", json=LOW_STOCK).status_code == 401


def test_the_limit_is_bounded(client, depot):
    assert client.get(
        "/alerts", params={"limit": 999_999}, headers=depot["headers"]
    ).status_code == 422
