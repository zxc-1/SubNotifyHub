from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from settings.runtime import reload_settings, set_settings
from tests.helpers.testclient_sessions import StartupCtxTestClient


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_single_container_all_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("APP_ROLE", "all")
    set_settings(None)
    reload_settings()
    app = create_app()
    return StartupCtxTestClient(app, raise_server_exceptions=False)


def _stamp_ready_state(app) -> None:
    app.state.startup_report = {
        "ok": True,
        "started_at": _iso_now(),
        "ready_at": _iso_now(),
        "hooks": [],
    }
    app.state.health_warnings = []
    app.state.notifier_worker = SimpleNamespace(
        running_workers=1,
        queue_size=0,
        max_queue_size=8,
    )
    app.state.ctx = SimpleNamespace(notifier_worker=app.state.notifier_worker)


def _extract_payload(response) -> dict[str, object]:
    body = response.json()
    assert body["success"] is True
    data = body["data"]
    assert isinstance(data, dict)
    return data


def test_dashboard_health_missing_runtime_state_degrades_readyz_and_health(monkeypatch: pytest.MonkeyPatch) -> None:
    with _make_single_container_all_client(monkeypatch) as client:
        _stamp_ready_state(client.app)
        client.app.state.dashboard_health = None
        client.app.state.service_manager = SimpleNamespace(
            services=[
                SimpleNamespace(name="dashboard_health"),
            ]
        )

        ready_response = client.get("/readyz")
        health_response = client.get("/health")

    ready_payload = _extract_payload(ready_response)
    health_payload = _extract_payload(health_response)

    assert ready_response.status_code == 200
    assert health_response.status_code == 200
    assert ready_payload["status"] == "degraded"
    assert health_payload["status"] == "degraded"
    assert ready_payload["degraded"] is True
    assert health_payload["degraded"] is True
    assert ready_payload["reasons"] == ["optional_capability_degraded"]
    assert health_payload["reasons"] == ["optional_capability_degraded"]
