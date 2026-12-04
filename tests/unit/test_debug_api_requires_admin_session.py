"""/debug/* 除了 DEBUG_ENABLE_DEBUG_API 开关，还要求管理后台登录会话。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from admin import routes_auth
from admin.routes_base import get_admin_user
from api import debug as debug_api
from bootstrap.http_errors import register_exception_handlers
from core.admin_auth import hash_password, save_admin_credentials
from settings.runtime import get_settings, reload_settings

PASSWORD = "correct-admin-password"

DEBUG_ROUTES = [
    ("post", "/debug/render"),
    ("get", "/debug/last-notifications"),
    ("get", "/debug/plugins"),
    ("get", "/debug/config"),
    ("get", "/debug/deadletter"),
]


@pytest.fixture(autouse=True)
def _admin_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PBKDF2_ITERATIONS", "100000")
    reload_settings()
    save_admin_credentials("admin", hash_password(PASSWORD), settings=get_settings(), must_change_password=False)


def _set_debug_flag(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    monkeypatch.setenv("DEBUG_ENABLE_DEBUG_API", "1" if enabled else "0")
    reload_settings()


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-session-secret")
    register_exception_handlers(app=app, settings=get_settings())
    app.include_router(routes_auth.router)
    app.include_router(debug_api.router)
    return TestClient(app)


def _logged_in_client() -> TestClient:
    client = _client()
    login = client.post("/admin/login", json={"username": "admin", "password": PASSWORD})
    assert login.status_code == 200, login.text
    return client


def _call(client: TestClient, method: str, path: str):
    if method == "post":
        return client.post(path, json={})
    return client.get(path)


@pytest.mark.parametrize("method,path", DEBUG_ROUTES)
def test_flag_on_without_session_is_rejected_before_the_handler_runs(monkeypatch: pytest.MonkeyPatch, method: str, path: str) -> None:
    _set_debug_flag(monkeypatch, True)
    monkeypatch.setenv("TMDB_API_KEY", "tmdb-secret-value-1234")
    reload_settings()

    with _client() as client:
        response = _call(client, method, path)

    assert response.status_code == 401
    body = response.json()
    assert body["success"] is False
    assert body["error"]["message"] == "UNAUTHORIZED"
    assert "tmdb" not in response.text.lower()


@pytest.mark.parametrize("method,path", DEBUG_ROUTES)
@pytest.mark.parametrize("logged_in", [False, True])
def test_flag_off_still_returns_404(monkeypatch: pytest.MonkeyPatch, method: str, path: str, logged_in: bool) -> None:
    _set_debug_flag(monkeypatch, False)

    with _logged_in_client() if logged_in else _client() as client:
        response = _call(client, method, path)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DISABLED"


@pytest.mark.parametrize("path", ["/debug/plugins", "/debug/config"])
def test_flag_on_with_admin_session_is_allowed(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _set_debug_flag(monkeypatch, True)

    with _logged_in_client() as client:
        response = client.get(path)

    assert response.status_code == 200, response.text
    assert response.json()["success"] is True


def test_every_debug_route_depends_on_the_admin_session() -> None:
    paths = set()
    for route in debug_api.router.routes:
        calls = [dep.call for dep in route.dependant.dependencies]
        assert get_admin_user in calls, route.path
        paths.add(route.path)
    assert paths == {path for _method, path in DEBUG_ROUTES}
