"""Test for the /health endpoint.

Requires Postgres to be running (see docker-compose.yml), because the
endpoint verifies the database connection.
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
