"""MediaHelp 连不上（连接失败、超时、5xx）不算密码错：不计入限流、不发「MediaHelp 登录失败」通知。

只 mock MediaHelp 的 HTTP（forward_bridge.auth.async_request_with_retry），登录判定和 handler 都走真实代码。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from forward_bridge import auth, auth_state, login_guard, routes
from forward_bridge import config as forward_config

IP = "203.0.113.7"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


class _Response:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload) if payload is not None else "error"

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    async def aclose(self) -> None:
        return None


@pytest.fixture
def mediahelp(monkeypatch: pytest.MonkeyPatch, tmp_path) -> SimpleNamespace:
    """假的 MediaHelp：behavior 是异常就抛（连不上），是 _Response 就返回。"""
    ns = SimpleNamespace(behavior=_Response(401), calls=0)

    async def fake_request(*_args: Any, **_kwargs: Any) -> _Response:
        ns.calls += 1
        if isinstance(ns.behavior, BaseException):
            raise ns.behavior
        return ns.behavior

    async def fake_client() -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json"))
    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_request)
    monkeypatch.setattr(auth, "get_retry_config", lambda _category: SimpleNamespace(max_retries=1, backoff=(0.0, 0.0)))
    return ns


@pytest.fixture
def handler(monkeypatch: pytest.MonkeyPatch, mediahelp: SimpleNamespace) -> SimpleNamespace:
    clock = _Clock()
    login_guard.reset_login_guard(clock=clock)
    ns = SimpleNamespace(clock=clock, notify=AsyncMock(return_value=None), mediahelp=mediahelp)
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "https://mediahelp.invalid")
    monkeypatch.setattr(routes, "notify_mediahelp", ns.notify)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", MagicMock(return_value=True))
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME="admin"))
    return ns


def _login(password: str = "pw-1"):
    request = SimpleNamespace(
        client=SimpleNamespace(host=IP),
        headers={},
        form=AsyncMock(return_value={"username": "admin", "password": password}),
    )
    return asyncio.run(routes.handle_login_access_token(request))


UNREACHABLE = [
    httpx.ConnectError("connection refused"),
    httpx.ConnectTimeout("connect timeout"),
    httpx.ReadTimeout("read timeout"),
    _Response(500),
    _Response(502),
    _Response(503),
]
UNREACHABLE_IDS = ["connect_error", "connect_timeout", "read_timeout", "http_500", "http_502", "http_503"]


@pytest.mark.parametrize("behavior", UNREACHABLE, ids=UNREACHABLE_IDS)
def test_unreachable_mediahelp_returns_a_distinct_error(handler: SimpleNamespace, behavior: Any) -> None:
    handler.mediahelp.behavior = behavior

    response = _login()

    assert response.status_code == 502
    body = json.loads(response.body)
    assert body["ok"] is False
    assert body["code"] == "MEDIAHELP_UNREACHABLE"
    assert body["message"].startswith("MediaHelp 连不上")
    handler.notify.assert_not_awaited()


@pytest.mark.parametrize("behavior", UNREACHABLE, ids=UNREACHABLE_IDS)
def test_unreachable_mediahelp_is_not_counted_toward_the_lock(handler: SimpleNamespace, behavior: Any) -> None:
    handler.mediahelp.behavior = behavior
    assert [_login().status_code for _ in range(10)] == [502] * 10
    assert login_guard.get_login_guard().retry_after(IP) == 0

    handler.mediahelp.behavior = _Response(401)
    assert [_login().status_code for _ in range(5)] == [401] * 5
    assert _login().status_code == 429


def test_wrong_password_still_counts_and_notifies_login_failed(handler: SimpleNamespace) -> None:
    handler.mediahelp.behavior = _Response(401)

    response = _login()

    assert response.status_code == 401
    assert json.loads(response.body)["code"] == "MEDIAHELP_LOGIN_FAILED"
    assert handler.notify.await_args.args[0] == "mediahelp_login_failed"


def test_unreachable_after_real_failures_keeps_their_count(handler: SimpleNamespace) -> None:
    handler.mediahelp.behavior = _Response(401)
    for _ in range(4):
        _login()
    handler.mediahelp.behavior = httpx.ConnectError("connection refused")
    assert _login().status_code == 502

    handler.mediahelp.behavior = _Response(401)
    assert _login().status_code == 401
    assert _login().status_code == 429


def test_unreachable_is_logged_as_unreachable_not_as_a_wrong_password(handler: SimpleNamespace) -> None:
    handler.mediahelp.behavior = httpx.ConnectError("connection refused")

    with _capture("forward_bridge") as records:
        _login()

    messages = [r.getMessage() for r in records if r.levelno >= logging.WARNING]
    assert any("MediaHelp 连不上" in m and "不计入" in m for m in messages), messages
    assert not any("测试登录失败" in m for m in messages), messages


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403])
async def test_outcome_auth_rejection_is_reachable_and_not_ok(mediahelp: SimpleNamespace, status: int) -> None:
    mediahelp.behavior = _Response(status)

    outcome = await auth.login_mediahelp_outcome("admin", "pw-1")

    assert (outcome.ok, outcome.unreachable, outcome.status_code) == (False, False, status)


@pytest.mark.asyncio
@pytest.mark.parametrize("behavior", UNREACHABLE, ids=UNREACHABLE_IDS)
async def test_outcome_transport_errors_and_5xx_are_unreachable(mediahelp: SimpleNamespace, behavior: Any) -> None:
    mediahelp.behavior = behavior

    outcome = await auth.login_mediahelp_outcome("admin", "pw-1")

    assert (outcome.ok, outcome.unreachable) == (False, True)
    assert outcome.status_code == (behavior.status_code if isinstance(behavior, _Response) else None)
    assert outcome.reason


@pytest.mark.asyncio
async def test_outcome_success_stores_the_token(mediahelp: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    mediahelp.behavior = _Response(200, {"data": {"access_token": "token-1"}})
    monkeypatch.setattr(auth, "set_mediahelp_token", lambda *_args, **_kwargs: True)

    outcome = await auth.login_mediahelp_outcome("admin", "pw-1")

    assert (outcome.ok, outcome.unreachable, outcome.status_code) == (True, False, 200)
    assert auth_state.get_mediahelp_state().login_username == "admin"


@pytest.mark.asyncio
async def test_bool_login_keeps_its_contract_for_the_relogin_paths(mediahelp: SimpleNamespace) -> None:
    mediahelp.behavior = _Response(503)
    assert await auth.login_mediahelp("admin", "pw-1") is False

    mediahelp.behavior = httpx.ConnectError("connection refused")
    with pytest.raises(httpx.ConnectError):
        await auth.login_mediahelp("admin", "pw-1")
