"""Tests for logging, metrics and the health probes."""

import json
import logging

import pytest

from app.core.logging import JsonFormatter, request_id_var, tenant_id_var
from app.core.metrics import metrics


@pytest.fixture(autouse=True)
def clean_metrics():
    metrics.reset()
    yield
    metrics.reset()


def record(**extra) -> logging.LogRecord:
    return logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
        **({"extra": extra} if False else {}),
    )


# --- the JSON formatter -------------------------------------------------


def test_a_log_line_is_one_json_object():
    line = JsonFormatter().format(record())

    payload = json.loads(line)
    assert payload["message"] == "hello world"
    assert payload["level"] == "info"
    assert payload["logger"] == "test"
    assert "\n" not in line


def test_extra_fields_are_included():
    entry = record()
    entry.duration_ms = 12.5
    entry.route = "/machines"

    payload = json.loads(JsonFormatter().format(entry))

    assert payload["duration_ms"] == 12.5
    assert payload["route"] == "/machines"


def test_the_request_id_is_attached_when_one_is_set():
    token = request_id_var.set("abc123")
    try:
        payload = json.loads(JsonFormatter().format(record()))
    finally:
        request_id_var.reset(token)

    assert payload["request_id"] == "abc123"


def test_no_request_id_outside_a_request():
    """Startup logs are real logs; they must not be dropped for lacking one."""
    payload = json.loads(JsonFormatter().format(record()))

    assert "request_id" not in payload


def test_the_tenant_is_attached_when_known():
    token = tenant_id_var.set("tenant-1")
    try:
        payload = json.loads(JsonFormatter().format(record()))
    finally:
        tenant_id_var.reset(token)

    assert payload["tenant_id"] == "tenant-1"


def test_an_unserialisable_extra_does_not_break_the_line():
    """Losing the log line that explains a failure is the worst outcome."""
    entry = record()
    entry.thing = object()

    payload = json.loads(JsonFormatter().format(entry))

    assert "thing" in payload


def test_an_exception_is_rendered_into_the_line():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        entry = record()
        entry.exc_info = sys.exc_info()
        payload = json.loads(JsonFormatter().format(entry))

    assert "ValueError: boom" in payload["exception"]


# --- request correlation ------------------------------------------------


def test_every_response_carries_a_request_id(client, depot):
    response = client.get("/machines", headers=depot["headers"])

    assert response.headers["X-Request-Id"]


def test_an_upstream_request_id_is_reused(client, depot):
    """So a trace survives a proxy or a call from another service."""
    response = client.get(
        "/machines",
        headers={**depot["headers"], "X-Request-Id": "from-the-proxy"},
    )

    assert response.headers["X-Request-Id"] == "from-the-proxy"


def test_two_requests_get_different_ids(client, depot):
    first = client.get("/machines", headers=depot["headers"])
    second = client.get("/machines", headers=depot["headers"])

    assert first.headers["X-Request-Id"] != second.headers["X-Request-Id"]


def test_credentials_never_reach_the_logs(client, depot, caplog):
    """A bearer token in a log file is a live credential in whatever
    system ingested that log, outliving its own expiry in backups."""
    token = depot["headers"]["Authorization"].split()[1]

    with caplog.at_level(logging.INFO):
        client.get("/machines", headers=depot["headers"])

    logged = " ".join(
        str(getattr(r, key, "")) for r in caplog.records for key in vars(r)
    )
    assert token not in logged
    assert "Authorization" not in logged
    assert "Bearer" not in logged


def test_a_password_never_reaches_the_logs(client, caplog):
    with caplog.at_level(logging.INFO):
        client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": "hunter2-secret"},
        )

    logged = " ".join(
        str(getattr(r, key, "")) for r in caplog.records for key in vars(r)
    )
    assert "hunter2-secret" not in logged


# --- metrics ------------------------------------------------------------


def test_requests_are_counted(client, depot):
    client.get("/machines", headers=depot["headers"])

    body = client.get("/metrics").text

    assert 'smartstock_requests_total{method="GET",route="/machines",status="200"}' in body


def test_the_route_template_is_recorded_not_the_id(client, depot):
    """One series per endpoint, not one per id ever requested."""
    client.get(f"/machines/{depot['machine_id']}", headers=depot["headers"])

    body = client.get("/metrics").text

    assert 'route="/machines/{machine_id}"' in body
    assert depot["machine_id"] not in body


def test_no_metric_carries_a_tenant_label(client, depot):
    """/metrics is scraped unauthenticated — a tenant label publishes
    the customer list, and explodes cardinality besides."""
    client.get("/machines", headers=depot["headers"])

    body = client.get("/metrics").text

    assert "tenant" not in body
    assert depot["tenant_id"] not in body


def test_failures_are_counted_separately_by_status(client, depot):
    client.get("/machines", headers=depot["headers"])
    # Cookies cleared as well as the header: the depot fixture signed up,
    # and a session cookie authenticates just as well as a bearer token.
    client.cookies.clear()
    client.get("/machines")  # now genuinely anonymous -> 401

    body = client.get("/metrics").text

    assert 'status="200"' in body
    assert 'status="401"' in body


def test_unmatched_paths_collapse_to_one_series(client):
    """Otherwise a 404 scan mints a time series per probed URL."""
    client.get("/no-such-thing")
    client.get("/nor-this")

    body = client.get("/metrics").text

    assert 'route="unmatched"' in body
    assert "no-such-thing" not in body


# The label must pin the method too: the depot fixture POSTs to
# /machines, so matching on the route alone picks up two separate series
# and concatenates them.
GET_MACHINES = 'method="GET",route="/machines"'


def test_latency_buckets_are_cumulative(client, depot):
    """A +Inf bucket smaller than the ones before it is an invalid
    histogram, and inflates every quantile drawn from it."""
    client.get("/machines", headers=depot["headers"])
    body = client.get("/metrics").text

    values = [
        float(line.rsplit(" ", 1)[1])
        for line in body.splitlines()
        if line.startswith("smartstock_request_duration_seconds_bucket")
        and GET_MACHINES in line
    ]

    assert values == sorted(values)
    assert values[-1] == 1  # the +Inf bucket holds every observation, once


def test_the_histogram_count_matches_the_request_count(client, depot):
    for _ in range(3):
        client.get("/machines", headers=depot["headers"])

    body = client.get("/metrics").text
    count_line = next(
        line
        for line in body.splitlines()
        if line.startswith("smartstock_request_duration_seconds_count")
        and GET_MACHINES in line
    )

    assert count_line.endswith(" 3")


def test_metrics_are_plain_text_for_prometheus(client):
    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")


# --- probes -------------------------------------------------------------


def test_liveness_does_not_touch_the_database(client, monkeypatch):
    """A database blip must not restart a perfectly healthy process."""
    import app.core.database as database

    def explode():  # pragma: no cover - must never be called
        raise AssertionError("liveness touched the database")

    monkeypatch.setattr(database, "SessionLocal", explode)

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_checks_the_database(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_probes_need_no_token(client):
    assert client.get("/health/live").status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200
