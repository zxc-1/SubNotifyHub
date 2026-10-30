"""401 后自动重新登录：MediaHelp 连不上不算登录失败，不发「MediaHelp 登录失败」通知。

只 mock MediaHelp 的 HTTP（原请求固定回 401；重新登录走真实的 forward_bridge.auth，只替掉它的 HTTP），
重新登录的判定和两条重试路径（mh_request_json / mh_request）都走真实代码。
"""

from __future__ import annotations

import contextlib
import json
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from forward_bridge import auth, auth_state, client, endpoints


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


class _LoginResponse:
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


class _ApiResponse:
    status_code = 401
    text = "Not authenticated"

    async def aclose(self) -> None:
        return None


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> SimpleNamespace:
    state = auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json")
    state.login_username, state.login_password = "admin", "pw-1"
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", state)
    ns = SimpleNamespace(login_behavior=_LoginResponse(401), events=[])

    async def fake_login_request(*_args: Any, **_kwargs: Any) -> _LoginResponse:
        if isinstance(ns.login_behavior, BaseException):
            raise ns.login_behavior
        return ns.login_behavior

    async def notify(event: str, _payload: dict) -> None:
        ns.events.append(event)

    async def fake_http_client() -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_http_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_login_request)
    monkeypatch.setattr(auth, "get_retry_config", lambda _category: SimpleNamespace(max_retries=1, backoff=(0.0, 0.0)))
    for module in (endpoints, client):
        monkeypatch.setattr(module, "get_client", AsyncMock(return_value=object()))
        monkeypatch.setattr(module, "mediahelp_headers", lambda with_auth=True: {})
        monkeypatch.setattr(module, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
        monkeypatch.setattr(module, "notify_mediahelp", notify)
    # 原请求一律 401，触发自动重新登录
    monkeypatch.setattr(endpoints, "async_request_with_retry_json", AsyncMock(return_value=(401, {"detail": "Not authenticated"}, "Not authenticated")))
    monkeypatch.setattr(client, "async_request_with_retry", AsyncMock(return_value=_ApiResponse()))
    return ns


async def _call(transport: str) -> int:
    if transport == "json":
        status, _data, _err, _snip = await endpoints.mh_request_json("GET", "/api/v1/subscription/list")
        return status
    resp = await client.mh_request("GET", "/api/v1/subscription/list")
    await resp.aclose()
    return resp.status_code


UNREACHABLE = [httpx.ConnectError("connection refused"), httpx.ReadTimeout("read timeout"), _LoginResponse(502), _LoginResponse(503)]
UNREACHABLE_IDS = ["connect_error", "read_timeout", "http_502", "http_503"]


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
@pytest.mark.parametrize("behavior", UNREACHABLE, ids=UNREACHABLE_IDS)
async def test_relogin_unreachable_is_not_reported_as_login_failed(env: SimpleNamespace, transport: str, behavior: Any) -> None:
    env.login_behavior = behavior

    with _capture("forward_bridge") as records:
        status = await _call(transport)

    # 原请求的 401 原样交回调用方，不抛异常
    assert status == 401
    assert env.events == ["mediahelp_not_authenticated"]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("自动重新登录" in m and "连不上" in m and "不是密码错" in m for m in warnings), warnings
    assert not any("重新登录 MediaHelp 失败" in r.getMessage() for r in records)


NOT_A_REJECTION = [_LoginResponse(429), _LoginResponse(404), _LoginResponse(200), _LoginResponse(200, {"data": {"access_token": "token-1"}})]
NOT_A_REJECTION_IDS = ["http_429", "http_404", "http_200_not_json", "token_store_failed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
@pytest.mark.parametrize("behavior", NOT_A_REJECTION, ids=NOT_A_REJECTION_IDS)
async def test_relogin_answers_that_are_not_a_rejection_are_not_reported_as_login_failed(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, transport: str, behavior: Any
) -> None:
    env.login_behavior = behavior
    # 只有 token_store_failed 这组会走到写 token：让它写失败
    monkeypatch.setattr(auth, "set_mediahelp_token", lambda *_args, **_kwargs: False)

    with _capture("forward_bridge") as records:
        status = await _call(transport)

    assert status == 401
    assert env.events == ["mediahelp_not_authenticated"]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("自动重新登录" in m and "不是密码错" in m for m in warnings), warnings
    assert not any("重新登录 MediaHelp 失败" in r.getMessage() for r in records)


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
async def test_relogin_rejected_still_reports_login_failed(env: SimpleNamespace, transport: str) -> None:
    env.login_behavior = _LoginResponse(401)

    status = await _call(transport)

    assert status == 401
    assert env.events == ["mediahelp_not_authenticated", "mediahelp_login_failed"]
