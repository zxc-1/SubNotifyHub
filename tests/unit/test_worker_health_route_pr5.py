from __future__ import annotations

from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings


def test_worker_role_keeps_minimal_health_route(monkeypatch) -> None:
    monkeypatch.setenv("APP_ROLE", "worker")
    set_settings(None)
    reload_settings()

    app = create_app()

    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert data["role"] == "worker"
        assert "/health" in data["detail"]

        admin_resp = client.get("/admin/")
        assert admin_resp.status_code == 404
