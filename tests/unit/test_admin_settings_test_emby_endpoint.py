from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app


class _DummyResp:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = ""  # best-effort diagnostics

    def json(self):
        return self._payload


class _DummyHttp:
    async def get(self, url: str, params=None, timeout: float | None = None):
        # Minimal routing based on URL suffix.
        if url.endswith("/Users"):
            return _DummyResp(200, [{"Id": "u1", "Name": "admin"}])
        if url.endswith("/System/Info/Public"):
            return _DummyResp(200, {"ServerName": "Emby", "Version": "4.8.0", "Id": "srv"})
        return _DummyResp(404, {})


def _make_client(monkeypatch) -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user

    async def _dummy_get_http_client():
        return _DummyHttp()

    import admin.routes_config as rc

    monkeypatch.setattr(rc, "get_http_client", _dummy_get_http_client)

    return TestClient(app)


def test_admin_settings_test_emby_validation(monkeypatch):
    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={})
        assert r.status_code == 400
        obj = r.json()
        assert obj.get("success") is False
        assert "缺少参数" in str((obj.get("error") or {}).get("message") or "")


def test_admin_settings_test_emby_success(monkeypatch):
    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.local:8096", "key": "k"})
        assert r.status_code == 200
        obj = r.json()
        assert obj.get("success") is True
        data = obj.get("data") or {}
        assert data.get("uid") == "u1"
        assert data.get("user") == "admin"
        server = data.get("server") or {}
        assert server.get("server_name") == "Emby"
