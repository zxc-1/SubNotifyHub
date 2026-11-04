"""只有 MediaHelp 明确拒绝才算登录失败（计入限流、发「MediaHelp 登录失败」通知）。

连不上（连接失败、超时、5xx）、MediaHelp 限流（429）、响应不是预期的登录结果（404 等其它 4xx、200 但不是 JSON）、
本地写 token 失败，都不算登录失败，各回一个能看懂的原因。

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
    ns = SimpleNamespace(clock=clock, notify=AsyncMock(return_value=None), persist=MagicMock(return_value=True), mediahelp=mediahelp)
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "https://mediahelp.invalid")
    monkeypatch.setattr(routes, "notify_mediahelp", ns.notify)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", ns.persist)
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME="admin"))
    return ns


def _login(password: str = "pw-1", *, username: str = "admin"):
    request = SimpleNamespace(
        client=SimpleNamespace(host=IP),
        headers={},
        form=AsyncMock(return_value={"username": username, "password": password}),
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


NOT_A_REJECTION = [
    (_Response(429), 503, "MEDIAHELP_RATE_LIMITED"),
    (_Response(404), 502, "MEDIAHELP_UNEXPECTED_RESPONSE"),
    (_Response(405), 502, "MEDIAHELP_UNEXPECTED_RESPONSE"),
    (_Response(422), 502, "MEDIAHELP_UNEXPECTED_RESPONSE"),
    (_Response(200), 502, "MEDIAHELP_UNEXPECTED_RESPONSE"),
]
NOT_A_REJECTION_IDS = ["http_429", "http_404", "http_405", "http_422", "http_200_not_json"]


@pytest.mark.parametrize("behavior,status,code", NOT_A_REJECTION, ids=NOT_A_REJECTION_IDS)
def test_answers_that_are_not_a_rejection_are_not_counted(handler: SimpleNamespace, behavior: Any, status: int, code: str) -> None:
    handler.mediahelp.behavior = behavior

    responses = [_login() for _ in range(10)]

    assert [r.status_code for r in responses] == [status] * 10
    body = json.loads(responses[0].body)
    assert (body["ok"], body["code"]) == (False, code)
    assert "不算登录失败" in body["message"]
    handler.notify.assert_not_awaited()
    assert login_guard.get_login_guard().retry_after(IP) == 0


@pytest.mark.parametrize(
    "retry_after,header,wait",
    [("90", "90", "等 2 分钟后再试"), ("30", "30", "等 30 秒后再试"), ("30.2", "31", "等 31 秒后再试"), ("60", "60", "等 1 分钟后再试")],
    ids=["90s", "30s", "fraction", "60s"],
)
def test_mediahelp_rate_limit_tells_how_long_to_wait(handler: SimpleNamespace, retry_after: str, header: str, wait: str) -> None:
    handler.mediahelp.behavior = _Response(429, headers={"Retry-After": retry_after})

    response = _login()

    assert response.status_code == 503
    assert response.headers.get("retry-after") == header
    body = json.loads(response.body)
    assert body["code"] == "MEDIAHELP_RATE_LIMITED"
    assert wait in body["message"] and "不算登录失败" in body["message"]
    handler.notify.assert_not_awaited()
    assert login_guard.get_login_guard().retry_after(IP) == 0


@pytest.mark.parametrize("headers", [{}, {"Retry-After": "soon"}, {"Retry-After": "0"}], ids=["missing", "garbage", "zero"])
def test_mediahelp_rate_limit_without_a_usable_retry_after_keeps_the_old_message(handler: SimpleNamespace, headers: dict[str, str]) -> None:
    handler.mediahelp.behavior = _Response(429, headers=headers)

    response = _login()

    assert response.status_code == 503
    assert "retry-after" not in response.headers
    assert json.loads(response.body)["message"] == "MediaHelp 在限流：这次不算登录失败。请稍等几分钟再试。"


@pytest.mark.parametrize(
    "value,seconds",
    [("90", 90), ("1.2", 2), ("0", None), ("-5", None), ("soon", None), ("", None), ("inf", None)],
    ids=["seconds", "fraction_rounds_up", "zero", "negative", "garbage", "empty", "inf"],
)
def test_parse_retry_after_seconds(value: str, seconds: int | None) -> None:
    assert auth.parse_retry_after_seconds(httpx.Headers({"Retry-After": value})) == seconds


def test_parse_retry_after_http_date() -> None:
    from datetime import UTC, datetime

    now = datetime(2015, 10, 21, 7, 28, 0, tzinfo=UTC)

    assert auth.parse_retry_after_seconds(httpx.Headers({"Retry-After": "Wed, 21 Oct 2015 07:30:00 GMT"}), now=now) == 120
    assert auth.parse_retry_after_seconds(httpx.Headers({"Retry-After": "Wed, 21 Oct 2015 07:27:00 GMT"}), now=now) is None
    assert auth.parse_retry_after_seconds(httpx.Headers({})) is None


@pytest.mark.parametrize(
    "seconds,advice",
    [
        (30, "等 30 秒后再试"),
        (59, "等 59 秒后再试"),
        (60, "等 1 分钟后再试"),
        (61, "等 2 分钟后再试"),
        (120, "等 2 分钟后再试"),
        (121, "等 3 分钟后再试"),
        (None, "稍等几分钟再试"),
    ],
)
def test_rate_limit_advice_rounds_up_to_minutes_and_uses_seconds_under_a_minute(seconds: int | None, advice: str) -> None:
    assert auth.not_a_login_failure_hint("rate_limited", retry_after_sec=seconds) == ("MediaHelp 在限流", advice)


def test_token_store_failure_is_a_server_error_not_a_login_failure(handler: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    handler.mediahelp.behavior = _Response(200, {"data": {"access_token": "token-1"}})
    monkeypatch.setattr(auth, "set_mediahelp_token", lambda *_args, **_kwargs: False)

    responses = [_login() for _ in range(6)]

    assert [r.status_code for r in responses] == [500] * 6
    body = json.loads(responses[0].body)
    assert (body["ok"], body["code"]) == (False, "MEDIAHELP_TOKEN_STORE_FAILED")
    assert "不算登录失败" in body["message"] and "/data" in body["message"]
    handler.notify.assert_not_awaited()
    assert login_guard.get_login_guard().retry_after(IP) == 0


REJECTED = [_Response(400), _Response(401), _Response(403), _Response(200, {"code": 1, "message": "用户名或密码错误", "data": {}})]
REJECTED_IDS = ["http_400", "http_401", "http_403", "http_200_without_token"]


@pytest.mark.parametrize("behavior", REJECTED, ids=REJECTED_IDS)
def test_explicit_rejection_counts_and_notifies(handler: SimpleNamespace, behavior: Any) -> None:
    handler.mediahelp.behavior = behavior

    assert [_login().status_code for _ in range(5)] == [401] * 5
    assert _login().status_code == 429
    assert handler.notify.await_args_list[0].args[0] == "mediahelp_login_failed"


# 绑定的用户名是 admin（handler fixture）：状态码只看 MediaHelp 怎么回，跟用户名对不对无关，探不出绑定的账号
@pytest.mark.parametrize("username", ["admin", "intruder"])
def test_unreachable_is_502_whatever_the_username(handler: SimpleNamespace, username: str) -> None:
    handler.mediahelp.behavior = httpx.ConnectError("connection refused")

    response = _login(username=username)

    assert response.status_code == 502
    assert json.loads(response.body)["code"] == "MEDIAHELP_UNREACHABLE"
    assert handler.mediahelp.calls == 1


@pytest.mark.parametrize("username", ["admin", "intruder"])
def test_rejection_is_the_same_401_whatever_the_username(handler: SimpleNamespace, username: str) -> None:
    handler.mediahelp.behavior = _Response(401)

    responses = [_login(username=username) for _ in range(5)]

    assert [r.status_code for r in responses] == [401] * 5
    body = json.loads(responses[0].body)
    assert (body["code"], body["message"]) == ("MEDIAHELP_LOGIN_FAILED", "login to MediaHelp failed")
    assert handler.mediahelp.calls == 5
    assert _login(username=username).status_code == 429


def test_accepted_but_unbound_username_saves_nothing_and_counts(handler: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    set_token = MagicMock(return_value=True)
    monkeypatch.setattr(auth, "set_mediahelp_token", set_token)
    handler.mediahelp.behavior = _Response(200, {"code": 0, "data": {"access_token": "intruder-token"}})
    state = auth_state.get_mediahelp_state()

    responses = [_login(username="intruder") for _ in range(5)]

    assert [r.status_code for r in responses] == [401] * 5
    assert json.loads(responses[0].body)["code"] == "MEDIAHELP_LOGIN_FAILED"
    assert handler.mediahelp.calls == 5
    set_token.assert_not_called()
    assert (state.token, state.login_username, state.login_password) == (None, None, None)
    handler.persist.assert_not_called()
    handler.notify.assert_not_awaited()
    assert _login(username="admin").status_code == 429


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


# 限流（429）时重试只会更久：通用重试会按 Retry-After 每次最多等 30 秒、重试好几轮，再把 429 交回来，
# 后台「测试 MediaHelp」（前端等 35 秒）和 Forward / Rex 客户端可能先超时。登录接口遇到 429 马上回「在限流、等多久」。
def _real_retry_with_fake_mediahelp(monkeypatch: pytest.MonkeyPatch, answers: list[httpx.Response]) -> SimpleNamespace:
    import core.http.retry as retry_module

    ns = SimpleNamespace(calls=0, sleeps=[])

    class _Client:
        async def request(self, *_args: Any, **_kwargs: Any) -> httpx.Response:
            ns.calls += 1
            return answers[min(ns.calls, len(answers)) - 1]

    async def fake_client() -> _Client:
        return _Client()

    async def fake_sleep(seconds: float) -> None:
        ns.sleeps.append(seconds)

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_client)
    monkeypatch.setattr(auth, "get_retry_config", lambda _category: SimpleNamespace(max_retries=3, backoff=(0.0, 1.0)))
    monkeypatch.setattr(retry_module.asyncio, "sleep", fake_sleep)
    return ns


def test_login_rate_limit_answers_at_once_without_retrying(monkeypatch: pytest.MonkeyPatch) -> None:
    ns = _real_retry_with_fake_mediahelp(monkeypatch, [httpx.Response(429, headers={"Retry-After": "90"})])

    outcome = asyncio.run(auth.request_mediahelp_login("admin", "pw-1"))

    assert ns.calls == 1
    assert ns.sleeps == []
    assert outcome.failure == "rate_limited" and outcome.retry_after_sec == 90


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_login_still_retries_a_temporary_5xx(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    ok = httpx.Response(200, json={"data": {"access_token": "synthetic-token"}})
    ns = _real_retry_with_fake_mediahelp(monkeypatch, [httpx.Response(status), ok])

    outcome = asyncio.run(auth.request_mediahelp_login("admin", "pw-1"))

    assert ns.calls == 2
    assert outcome.ok is True
