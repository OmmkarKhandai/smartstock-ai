"""Tests for sensor reading ingest and queries."""

import datetime


def utc(offset_minutes: int = 0) -> str:
    moment = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
        minutes=offset_minutes
    )
    return moment.isoformat()


def ingest(client, depot, readings, who=None):
    return client.post(
        "/sensor-readings",
        json={"readings": readings},
        headers=who or depot["headers"],
    )


def reading(depot, sensor_type="temperature_c", value=4.5, offset=-1):
    return {
        "machine_id": depot["machine_id"],
        "sensor_type": sensor_type,
        "value": value,
        "recorded_at": utc(offset),
    }


def test_ingest_a_single_reading(client, depot):
    response = ingest(client, depot, [reading(depot)])

    assert response.status_code == 201
    assert response.json() == {"created": 1}


def test_ingest_a_batch(client, depot):
    batch = [reading(depot, value=float(i), offset=-i - 1) for i in range(50)]

    response = ingest(client, depot, batch)

    assert response.status_code == 201
    assert response.json()["created"] == 50


def test_readings_come_back_newest_first(client, depot):
    ingest(
        client,
        depot,
        [
            reading(depot, value=1.0, offset=-30),
            reading(depot, value=2.0, offset=-20),
            reading(depot, value=3.0, offset=-10),
        ],
    )

    listed = client.get("/sensor-readings", headers=depot["headers"]).json()

    assert [r["value"] for r in listed] == [3.0, 2.0, 1.0]


def test_recorded_at_is_kept_distinct_from_created_at(client, depot):
    """A simulator backfilling history relies on these differing."""
    ingest(client, depot, [reading(depot, offset=-60 * 24)])

    row = client.get("/sensor-readings", headers=depot["headers"]).json()[0]

    assert row["recorded_at"] != row["created_at"]


def test_an_empty_batch_is_rejected(client, depot):
    assert ingest(client, depot, []).status_code == 422


def test_a_reading_from_the_future_is_rejected(client, depot):
    """Device clocks drift, but an hour ahead is not drift."""
    response = ingest(client, depot, [reading(depot, offset=60)])

    assert response.status_code == 400
    assert "future" in response.json()["detail"]


def test_a_slightly_skewed_device_clock_is_accepted(client, depot):
    assert ingest(client, depot, [reading(depot, offset=1)]).status_code == 201


def test_a_batch_naming_an_unknown_machine_is_rejected(client, depot):
    response = ingest(
        client,
        depot,
        [
            reading(depot),
            {
                "machine_id": "00000000-0000-0000-0000-000000000000",
                "sensor_type": "temperature_c",
                "value": 1.0,
                "recorded_at": utc(-1),
            },
        ],
    )

    assert response.status_code == 404


def test_a_rejected_batch_stores_nothing(client, depot):
    """All-or-nothing: a partial write leaves the caller unable to resend."""
    ingest(
        client,
        depot,
        [
            reading(depot),
            {
                "machine_id": "00000000-0000-0000-0000-000000000000",
                "sensor_type": "temperature_c",
                "value": 1.0,
                "recorded_at": utc(-1),
            },
        ],
    )

    assert client.get("/sensor-readings", headers=depot["headers"]).json() == []


def test_another_tenants_machine_is_rejected(client, make_tenant, depot):
    other = make_tenant("Beta Vending")

    response = ingest(client, depot, [reading(depot)], who=other["headers"])

    assert response.status_code == 404


def test_another_tenants_readings_are_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    ingest(client, depot, [reading(depot)])

    assert client.get("/sensor-readings", headers=other["headers"]).json() == []


def test_filter_by_sensor_type(client, depot):
    ingest(
        client,
        depot,
        [
            reading(depot, sensor_type="temperature_c", value=4.0),
            reading(depot, sensor_type="humidity_pct", value=55.0, offset=-2),
        ],
    )

    listed = client.get(
        "/sensor-readings",
        params={"sensor_type": "humidity_pct"},
        headers=depot["headers"],
    ).json()

    assert [r["value"] for r in listed] == [55.0]


def test_filter_by_time_window(client, depot):
    ingest(
        client,
        depot,
        [
            reading(depot, value=1.0, offset=-120),
            reading(depot, value=2.0, offset=-5),
        ],
    )
    cutoff = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=60)
    ).isoformat()

    listed = client.get(
        "/sensor-readings", params={"since": cutoff}, headers=depot["headers"]
    ).json()

    assert [r["value"] for r in listed] == [2.0]


def test_limit_caps_the_result_size(client, depot):
    ingest(
        client,
        depot,
        [reading(depot, value=float(i), offset=-i - 1) for i in range(10)],
    )

    listed = client.get(
        "/sensor-readings", params={"limit": 3}, headers=depot["headers"]
    ).json()

    assert len(listed) == 3


def test_an_absurd_limit_is_rejected(client, depot):
    response = client.get(
        "/sensor-readings", params={"limit": 1_000_000}, headers=depot["headers"]
    )

    assert response.status_code == 422


def test_staff_may_report_readings(client, depot):
    """Reporting what the hardware saw is the same kind of act as a sale."""
    staff = depot["add_user"]("staff")

    assert ingest(client, depot, [reading(depot)], who=staff["headers"]).status_code == 201


def test_readings_require_a_token(client):
    assert client.get("/sensor-readings").status_code == 401
    assert client.post("/sensor-readings", json={"readings": []}).status_code == 401


def test_readings_cannot_be_edited_or_deleted(client, depot):
    """sensor_readings is insert-only, so no such routes exist (404, not 405)."""
    ingest(client, depot, [reading(depot)])
    row = client.get("/sensor-readings", headers=depot["headers"]).json()[0]

    assert client.patch(
        f"/sensor-readings/{row['id']}", json={"value": 99.0}, headers=depot["headers"]
    ).status_code == 404
    assert client.delete(
        f"/sensor-readings/{row['id']}", headers=depot["headers"]
    ).status_code == 404
