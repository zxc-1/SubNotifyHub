from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from itsdangerous import TimestampSigner
from starlette.middleware.sessions import SessionMiddleware

from api import debug as debug_api
from api.responses import error_response
from core.admin_auth import ADMIN_SESSION_VERSION_SESSION_KEY, save_admin_credentials
from core.exceptions.base import AppException
from ports.settings_provider import clear_settings_provider, set_settings_provider
from settings.all import Settings

_TEST_SESSION_SECRET = "debug-api-regression-test-signing-key"
_DEBUG_ENDPOINTS = [
    ("POST", "/debug/render", 400),
    ("GET", "/debug/last-notifications", 200),
    ("GET", "/debug/plugins", 200),
    ("GET", "/debug/config", 200),
    ("GET", "/debug/deadletter", 200),
]


@pytest.fixture
def debug_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[FastAPI, Settings, dict[str, str]]]:
    env_file = tmp_path / "debug.env"
    env_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("ENV_PATH", str(env_file))
    settings = Settings(
        _env_file=None,
        DEBUG_ENABLE_DEBUG_API=True,
        ADMIN_PASSWORD_FILE=str(tmp_path / "admin.json"),
        NOTIFIER_DEADLETTER_DIR=str(tmp_path / "deadletter"),
        APP_NAME="Debug regression app",
    )
    version = save_admin_credentials("debug-admin", "unused-test-password-hash", settings=settings)

    def provider() -> Settings:
        return settings

    set_settings_provider(provider)
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key=_TEST_SESSION_SECRET)
    app.state.ctx = SimpleNamespace(notification_history=[])
    app.include_router(debug_api.router)

    @app.exception_handler(AppException)
    async def handle_app_error(_request: Request, exc: AppException) -> JSONResponse:
        return error_response(exc.error_code, str(exc), status_code=exc.status_code)

    try:
        yield app, settings, {"admin_logged_in": "debug-admin", ADMIN_SESSION_VERSION_SESSION_KEY: version}
    finally:
        clear_settings_provider(provider)


async def _request(
    app: FastAPI,
    method: str,
    path: str,
    session: dict[str, str] | None = None,
    *,
    signing_key: str = _TEST_SESSION_SECRET,
) -> httpx.Response:
    cookies = {}
    if session is not None:
        payload = base64.b64encode(json.dumps(session).encode("utf-8"))
        cookies["session"] = TimestampSigner(signing_key).sign(payload).decode("ascii")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver", cookies=cookies) as client:
        # Invalid render input exercises the real validation path without media/network side effects.
        return await client.request(method, path, json=[] if method == "POST" else None)


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "_allowed_status"), _DEBUG_ENDPOINTS)
async def test_debug_endpoints_reject_anonymous_requests(debug_env, method: str, path: str, _allowed_status: int) -> None:
    app, _, _ = debug_env

    response = await _request(app, method, path)

    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "_allowed_status"), _DEBUG_ENDPOINTS)
async def test_disabled_debug_endpoints_stay_hidden(debug_env, method: str, path: str, _allowed_status: int) -> None:
    app, settings, _ = debug_env
    settings.DEBUG_ENABLE_DEBUG_API = False

    response = await _request(app, method, path)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DISABLED"


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "allowed_status"), _DEBUG_ENDPOINTS)
async def test_debug_endpoints_accept_current_admin_session(debug_env, method: str, path: str, allowed_status: int) -> None:
    app, _, session = debug_env

    response = await _request(app, method, path, session)

    assert response.status_code == allowed_status


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_session", ["missing_version", "stale_version", "wrong_user", "bad_signature"])
async def test_debug_rejects_invalid_admin_sessions(debug_env, invalid_session: str) -> None:
    app, _, session = debug_env
    session = dict(session)
    signing_key = _TEST_SESSION_SECRET
    if invalid_session == "missing_version":
        session.pop(ADMIN_SESSION_VERSION_SESSION_KEY)
    elif invalid_session == "stale_version":
        session[ADMIN_SESSION_VERSION_SESSION_KEY] = "revoked-session-generation"
    elif invalid_session == "wrong_user":
        session["admin_logged_in"] = "another-user"
    else:
        signing_key = "different-test-signing-key"

    response = await _request(app, "GET", "/debug/config", session, signing_key=signing_key)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_debug_rejects_session_after_admin_credentials_rotate(debug_env) -> None:
    app, settings, session = debug_env
    before = await _request(app, "GET", "/debug/plugins", session)
    assert before.status_code == 200

    new_version = save_admin_credentials("debug-admin", "rotated-test-password-hash", settings=settings)
    stale = await _request(app, "GET", "/debug/plugins", session)
    current = await _request(app, "GET", "/debug/plugins", {**session, ADMIN_SESSION_VERSION_SESSION_KEY: new_version})

    assert stale.status_code == 401
    assert current.status_code == 200


@pytest.mark.asyncio
async def test_debug_config_redacts_account_payloads_and_complete_secret_values(debug_env) -> None:
    # 整串遮挡，和配置页的账号密码一样回 "****"：不透露长度和首尾字符
    app, settings, session = debug_env
    settings.HDHIVE_ACCOUNTS = json.dumps([{"username": "test-account", "password": "prefix-test-password-suffix"}])
    settings.TG_BOT_TOKEN = "prefix-test-bot-token-suffix"

    response = await _request(app, "GET", "/debug/config", session)

    assert response.status_code == 200
    values = response.json()["data"]["settings"]
    assert values["HDHIVE_ACCOUNTS"] == "****"
    assert values["TG_BOT_TOKEN"] == "****"
    assert values["APP_NAME"] == "Debug regression app"


def test_debug_config_recursively_masks_nested_credentials() -> None:
    value = {
        "name": "readable-service",
        "connection": {"password": "nested-test-password", "timeout": 30},
        "providers": [{"access_token": "nested-test-token", "enabled": True}],
    }

    masked = debug_api._mask_value("CONFIGURATION", value)

    assert masked == {
        "name": "readable-service",
        "connection": {"password": "****", "timeout": 30},
        "providers": [{"access_token": "****", "enabled": True}],
    }
    assert value["connection"]["password"] == "nested-test-password"


@pytest.mark.parametrize(("value", "expected"), [(None, None), ("", ""), ("test-secret-fragments", "****")])
def test_debug_config_does_not_reveal_secret_fragments(value: object, expected: object) -> None:
    assert debug_api._mask_value("API_KEY", value) == expected
