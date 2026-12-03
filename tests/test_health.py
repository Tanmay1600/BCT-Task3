"""Tests for GET /health endpoint."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_connected(monkeypatch):
    monkeypatch.setattr("app.api.routes.health.check_db_connection", lambda: (True, "connected"))
    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"]["connected"] is True
    assert body["currency"] == "INR"


def test_health_degraded_when_db_unavailable(monkeypatch):
    monkeypatch.setattr(
        "app.api.routes.health.check_db_connection",
        lambda: (False, "connection refused"),
    )
    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["database"]["connected"] is False
