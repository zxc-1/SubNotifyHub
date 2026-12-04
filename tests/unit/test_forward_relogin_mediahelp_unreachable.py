"""401 后自动重新登录：不是 MediaHelp 明确拒绝就不算登录失败，不发「MediaHelp 登录失败」通知。

连接失败、超时照样抛给调用方（和原请求连不上一样），调用方据此报「连不上 / 执行失败」，不会被当成普通的 401。
只 mock MediaHelp 的 HTTP（原请求固定回 401；重新登录走真实的 forward_bridge.auth，只替掉它的 HTTP），
重新登录的判定、两条重试路径（mh_request_json / mh_request）和下游调用方都走真实代码。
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
    def __init__(self, status_code: int, payload: Any = None, *, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload) if payload is not None else "error"
        self.headers = httpx.Headers(headers or {})

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    async def aclose(self) -> None:
        return None


class _ApiResponse:
    status_code = 401
    text = "Not authenticated"

    def __init__(self) -> None:
        self.close_calls = 0

    async def aclose(self) -> None:
        self.close_calls += 1


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> SimpleNamespace:
    state = auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json")
    state.login_username, state.login_password = "admin", "pw-1"
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", state)
    ns = SimpleNamespace(login_behavior=_LoginResponse(401), events=[], api_response=_ApiResponse())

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
    monkeypatch.setattr(client, "async_request_with_retry", AsyncMock(return_value=ns.api_response))
    return ns


async def _call(transport: str) -> int:
    if transport == "json":
        status, _data, _err, _snip = await endpoints.mh_request_json("GET", "/api/v1/subscription/list")
        return status
    resp = await client.mh_request("GET", "/api/v1/subscription/list")
    await resp.aclose()
    return resp.status_code


TRANSPORT_ERRORS = [httpx.ConnectError("connection refused"), httpx.ReadTimeout("read timeout")]
TRANSPORT_ERROR_IDS = ["connect_error", "read_timeout"]


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
@pytest.mark.parametrize("behavior", TRANSPORT_ERRORS, ids=TRANSPORT_ERROR_IDS)
async def test_relogin_connection_failure_propagates_and_is_not_reported_as_login_failed(env: SimpleNamespace, transport: str, behavior: Any) -> None:
    env.login_behavior = behavior

    # 和原请求连不上一样抛给调用方：调用方按「连不上 / 执行失败」处理，而不是拿到一个普通的 401
    with _capture("forward_bridge") as records, pytest.raises(type(behavior)):
        await _call(transport)

    assert env.events == ["mediahelp_not_authenticated"]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("自动重新登录" in m and "连不上" in m and "不是密码错" in m for m in warnings), warnings
    assert not any("重新登录 MediaHelp 失败" in r.getMessage() for r in records)
    if transport == "response":
        # 抛出前关掉原来那个 401 响应，调用方拿不到它，没人会再关
        assert env.api_response.close_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
@pytest.mark.parametrize("status", [502, 503])
async def test_relogin_mediahelp_5xx_is_not_reported_as_login_failed(env: SimpleNamespace, transport: str, status: int) -> None:
    env.login_behavior = _LoginResponse(status)

    with _capture("forward_bridge") as records:
        result = await _call(transport)

    # MediaHelp 回了 5xx：原请求的 401 原样交回调用方（和 main 一样），只是不再发「登录失败」通知
    assert result == 401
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
async def test_relogin_rate_limited_warning_tells_how_long_to_wait(env: SimpleNamespace, transport: str) -> None:
    env.login_behavior = _LoginResponse(429, headers={"Retry-After": "45"})

    with _capture("forward_bridge") as records:
        status = await _call(transport)

    assert status == 401
    assert env.events == ["mediahelp_not_authenticated"]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert any("自动重新登录" in m and "MediaHelp 在限流" in m and "等 45 秒后再试" in m for m in warnings), warnings


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["json", "response"])
async def test_relogin_rejected_still_reports_login_failed(env: SimpleNamespace, transport: str) -> None:
    env.login_behavior = _LoginResponse(401)

    status = await _call(transport)

    assert status == 401
    assert env.events == ["mediahelp_not_authenticated", "mediahelp_login_failed"]


# ---- 下游调用方：重新登录连不上时，不能被当成普通的 401（报假成功、报 http_401、清空订阅缓存） ----


@pytest.mark.asyncio
async def test_tg_run_reports_failure_when_relogin_cannot_connect(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    import tg_bot.features.mediahelp.handlers as handlers

    sent: list[str] = []

    async def send(_chat_id: int, text: str, **_kwargs: Any) -> int:
        sent.append(text)
        return 1

    async def no_refresh(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(handlers, "tg_send_message", send)
    monkeypatch.setattr(handlers, "refresh_sub_cache", no_refresh)
    monkeypatch.setattr(handlers, "have_token", lambda: True)
    monkeypatch.setattr(handlers, "SUB_CACHE", {("tv", 123): {"uuid": "u-123", "name": "Foo", "media_type": "tv"}})
    env.login_behavior = httpx.ConnectError("connection refused")

    await handlers.handle_cmd_run(1001, ["123"])

    # 执行请求其实没成：不能回「✅ 已触发执行」
    assert not any("已触发执行" in text for text in sent), sent
    assert "执行失败" in sent[-1]


@pytest.mark.asyncio
async def test_admin_mediahelp_test_reports_unreachable_when_relogin_cannot_connect(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.mediahelp import usecases as mediahelp_usecases

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.invalid")
    monkeypatch.setattr(mediahelp_usecases, "have_token", lambda: True)
    env.login_behavior = httpx.ConnectError("connection refused")

    result = await mediahelp_usecases.test()

    # 不是「http_401」（像是 token / 密码的问题），而是连不上
    assert result["ok"] is False
    assert result.get("code") == "MEDIAHELP_UNREACHABLE", result


@pytest.mark.asyncio
async def test_forced_subscription_refresh_keeps_the_cache_when_relogin_cannot_connect(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from forward_bridge import sub_cache

    cached = {("tv", 101): {"uuid": "u-101", "name": "existing", "media_type": "tv"}}
    monkeypatch.setattr(sub_cache, "SUB_CACHE", dict(cached))
    monkeypatch.setattr(sub_cache, "SUB_CACHE_TIME", 0.0)
    monkeypatch.setattr(sub_cache, "SUB_CACHE_LAST_REFRESH_ATTEMPT", -100.0)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    env.login_behavior = httpx.ConnectError("connection refused")

    # 刷新失败要抛出来（jobs 据此不清 pending），不能把「列表请求 401」当成「没有订阅」清空缓存
    with pytest.raises(httpx.ConnectError):
        await sub_cache._refresh_sub_cache_impl(force=True)

    assert sub_cache.SUB_CACHE == cached
