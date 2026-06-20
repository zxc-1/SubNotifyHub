from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

from core.bootstrap import create_app


def test_admin_hdhive_checkin_all_returns_error_payload_on_runner_exception(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _boom() -> list[dict[str, object]]:
        raise RuntimeError("runner failed")

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _boom)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_ERROR"
    assert "签到异常：RuntimeError" in body["error"]["message"]


def test_admin_hdhive_checkin_rejects_malformed_json_without_running_all(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()
    calls: list[str] = []

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _all_accounts() -> list[dict[str, object]]:
        calls.append("all")
        return []

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/admin/api/hdhive/checkin/run",
            content="{",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400, response.text
    assert calls == []


def test_admin_hdhive_checkin_rejects_whitespace_json_body_without_running_all(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()
    calls: list[str] = []

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _all_accounts() -> list[dict[str, object]]:
        calls.append("all")
        return []

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/admin/api/hdhive/checkin/run",
            content="   ",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400, response.text
    assert calls == []
