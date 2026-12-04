"""Forward 测试登录限流：同一来源 IP 10 分钟内失败 5 次后返回 429，失败通知全局限频。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from forward_bridge import config as forward_config
from forward_bridge import login_guard, routes
from tests.helpers.mediahelp_login import patch_mediahelp_login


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


@pytest.fixture
def clock() -> _Clock:
    fake = _Clock()
    # 汇总通知的定时器只记下来不触发（见 test_forward_login_failure_summary.py），不起真实定时器
    login_guard.reset_login_guard(clock=fake, scheduler=lambda _delay, _callback: True)
    return fake


@pytest.fixture
def deps(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    ns = SimpleNamespace(
        login=AsyncMock(return_value=False),
        notify=AsyncMock(return_value=None),
        persist=MagicMock(return_value=True),
        refresh=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://mediahelp.local")
    patch_mediahelp_login(monkeypatch, ns.login)
    monkeypatch.setattr(routes, "notify_mediahelp", ns.notify)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", ns.persist)
    monkeypatch.setattr(routes, "refresh_sub_cache", ns.refresh)
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME="admin"))
    return ns


def _request(username: str, password: str, ip: str) -> SimpleNamespace:
    return SimpleNamespace(
        client=SimpleNamespace(host=ip),
        headers={},
        form=AsyncMock(return_value={"username": username, "password": password}),
    )


def _login(username: str = "admin", password: str = "pw-1", *, ip: str = "203.0.113.7"):
    return asyncio.run(routes.handle_login_access_token(_request(username, password, ip)))


def _lock_warnings(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    return [r for r in records if r.levelno == logging.WARNING and "WEBHOOK_TRUSTED_PROXY_IPS" in r.getMessage()]


def test_sixth_failure_in_window_is_rejected_before_upstream(clock: _Clock, deps: SimpleNamespace) -> None:
    assert [_login().status_code for _ in range(5)] == [401] * 5
    assert deps.login.await_count == 5

    clock.now += 30
    locked = _login()

    assert locked.status_code == 429
    assert locked.headers["Retry-After"] == "570"
    body = json.loads(locked.body)
    assert body["ok"] is False
    assert body["code"] == "LOGIN_RATE_LIMITED"
    assert deps.login.await_count == 5
    assert deps.notify.await_count == 1


def test_lock_is_per_source_ip(clock: _Clock, deps: SimpleNamespace) -> None:
    for _ in range(5):
        _login(ip="203.0.113.7")

    assert _login(ip="203.0.113.7").status_code == 429
    assert _login(ip="198.51.100.2").status_code == 401
    assert deps.login.await_count == 6


def test_lock_expires_when_failures_leave_the_window(clock: _Clock, deps: SimpleNamespace) -> None:
    for _ in range(5):
        _login()

    clock.now += 599
    assert _login().headers["Retry-After"] == "1"

    clock.now += 1
    assert _login().status_code == 401
    assert deps.login.await_count == 6


def test_success_clears_previous_failures(clock: _Clock, deps: SimpleNamespace) -> None:
    for _ in range(4):
        _login()
    deps.login.return_value = True
    assert _login().status_code == 200

    deps.login.return_value = False
    assert [_login().status_code for _ in range(5)] == [401] * 5
    assert _login().status_code == 429


def test_unbound_username_counts_and_lock_hides_which_username_was_tried(clock: _Clock, deps: SimpleNamespace) -> None:
    # MediaHelp 接受了这个账号密码，但不是绑定的用户名：回 401，照样算一次失败
    deps.login.return_value = True
    assert [_login("intruder").status_code for _ in range(5)] == [401] * 5
    assert deps.login.await_count == 5

    for username in ("admin", "intruder"):
        locked = _login(username)
        assert locked.status_code == 429
        assert json.loads(locked.body)["code"] == "LOGIN_RATE_LIMITED"
    assert deps.login.await_count == 5


def test_empty_fields_are_not_counted(clock: _Clock, deps: SimpleNamespace) -> None:
    assert [_login(password="").status_code for _ in range(10)] == [422] * 10
    assert _login().status_code == 401


def test_concurrent_attempts_reach_upstream_at_most_five_times(clock: _Clock, deps: SimpleNamespace) -> None:
    async def scenario() -> list[int]:
        gate = asyncio.Event()

        async def slow_login(_username: str, _password: str) -> bool:
            await gate.wait()
            return False

        deps.login.side_effect = slow_login
        tasks = [asyncio.create_task(routes.handle_login_access_token(_request("admin", "pw-1", "203.0.113.7"))) for _ in range(10)]
        for _ in range(5):
            await asyncio.sleep(0)
        gate.set()
        responses = await asyncio.gather(*tasks)
        return sorted(response.status_code for response in responses)

    assert asyncio.run(scenario()) == [401] * 5 + [429] * 5
    assert deps.login.await_count == 5


def test_failure_notifications_are_throttled_and_carry_the_suppressed_count(clock: _Clock, deps: SimpleNamespace) -> None:
    for ip in ("203.0.113.1", "203.0.113.2", "203.0.113.3"):
        assert _login(ip=ip).status_code == 401
    assert deps.notify.await_count == 1

    clock.now += 600
    assert _login(ip="203.0.113.4").status_code == 401

    assert deps.notify.await_count == 2
    first, second = (call.args for call in deps.notify.await_args_list)
    assert first[0] == second[0] == "mediahelp_login_failed"
    assert "suppressed_failures" not in first[1]
    assert second[1]["suppressed_failures"] == 2


def test_lockout_is_logged_once_with_proxy_hint(clock: _Clock, deps: SimpleNamespace) -> None:
    with _capture("forward_bridge") as records:
        for _ in range(4):
            _login()
        assert _lock_warnings(records) == []
        _login()
        _login()

    warnings = _lock_warnings(records)
    assert len(warnings) == 1
    assert "429" in warnings[0].getMessage()


def test_locked_request_concludes_as_rejected_not_done(clock: _Clock, deps: SimpleNamespace) -> None:
    for _ in range(5):
        _login()

    with _capture("forward_bridge") as records:
        assert _login().status_code == 429

    conclusions = [r for r in records if "转发桥 测试登录" in r.getMessage() and not r.getMessage().startswith("▶️")]
    assert len(conclusions) == 1
    assert conclusions[0].levelno == logging.WARNING
    assert "已拒绝" in conclusions[0].getMessage()
