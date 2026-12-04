"""POST /admin/api/config/test/tmdb：直接请求 TMDB /3/authentication 校验 v3 API Key（不走带缓存的网关）。"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import admin.routes_config as rc
from admin.routes_base import get_admin_user
from core.bootstrap import create_app

pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")

URL = "/admin/api/config/test/tmdb"
V4_TOKEN = "eyJhbGciOiJIUzI1NiJ9.payload.sig"


class _Resp:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


def _client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    return TestClient(app)


def _install(monkeypatch: pytest.MonkeyPatch, *, saved_key: str = "", reply: Any = None, raises: Exception | None = None) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    fake_settings = type("S", (), {})()
    fake_settings.TMDB_API_KEY = saved_key
    monkeypatch.setattr(rc, "get_settings", lambda: fake_settings)

    class _FakeHttp:
        async def get(self, url: str, *, params: dict[str, Any], timeout: float) -> Any:
            calls.append((url, dict(params)))
            if raises is not None:
                raise raises
            return reply

    async def _fake_get_http_client() -> _FakeHttp:
        return _FakeHttp()

    monkeypatch.setattr(rc, "get_http_client", _fake_get_http_client)
    return calls


def _error_message(resp: Any) -> str:
    return str((resp.json().get("error") or {}).get("message") or "")


def test_tmdb_test_uses_saved_key_when_form_value_is_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, saved_key="saved-v3-key", reply=_Resp(200, {"success": True, "status_code": 1}))

    with _client() as c:
        r = c.post(URL, json={"key": "sa****ey"})

    assert r.status_code == 200, r.text
    # 信封中间件会去掉 ok 字段，前端拿到的是 message。
    assert r.json().get("data") == {"message": "TMDB 已接受这个 v3 API Key"}
    assert calls == [("https://api.themoviedb.org/3/authentication", {"api_key": "saved-v3-key"})]


def test_tmdb_test_rejected_v4_token_hints_v3_key(monkeypatch: pytest.MonkeyPatch) -> None:
    rejected = _Resp(401, {"success": False, "status_code": 7, "status_message": "Invalid API key: You must be granted a valid key."})
    calls = _install(monkeypatch, reply=rejected)

    with _client() as c:
        r = c.post(URL, json={"key": V4_TOKEN})

    assert r.status_code == 400, r.text
    assert "v4" in _error_message(r)
    assert "v3 API Key" in _error_message(r)
    assert calls == [("https://api.themoviedb.org/3/authentication", {"api_key": V4_TOKEN})]


def test_tmdb_test_rejected_v3_key_reports_invalid_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, reply=_Resp(401, {"success": False, "status_code": 7, "status_message": "Invalid API key"}))

    with _client() as c:
        r = c.post(URL, json={"key": "bad-v3-key"})

    assert r.status_code == 400, r.text
    assert "无效" in _error_message(r)
    assert "v4" not in _error_message(r)


def test_tmdb_test_without_any_key_is_400_and_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, saved_key="")

    with _client() as c:
        r = c.post(URL, json={"key": ""})

    assert r.status_code == 400, r.text
    assert "TMDB_API_KEY" in _error_message(r)
    assert calls == []


def test_tmdb_test_network_error_is_502(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, raises=httpx.ConnectError("connect refused"))

    with _client() as c:
        r = c.post(URL, json={"key": "k"})

    assert r.status_code == 502, r.text
    assert "TMDB" in _error_message(r)
