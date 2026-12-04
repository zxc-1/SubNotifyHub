"""「MediaHelp 登录失败」通知限频期内被压下的次数不丢：窗口结束时还有没报的，补发一条汇总。

时钟和定时器都注入：_Scheduler 只记下 (delay, callback)，由测试推进时钟后手动触发，不起真实定时器。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from forward_bridge import config as forward_config
from forward_bridge import login_guard, routes
from forward_bridge.notify_ctx import reset_notify_ctx, set_notify_ctx
from tests.helpers.mediahelp_login import patch_mediahelp_login


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Scheduler:
    def __init__(self) -> None:
        self.calls: list[tuple[float, object]] = []

    def __call__(self, delay: float, callback) -> bool:
        self.calls.append((delay, callback))
        return True

    def fire(self) -> None:
        _delay, callback = self.calls.pop(0)
        asyncio.run(callback())


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    clock, scheduler = _Clock(), _Scheduler()
    login_guard.reset_login_guard(clock=clock, scheduler=scheduler)
    ns = SimpleNamespace(clock=clock, scheduler=scheduler, notify=AsyncMock(return_value=None), login=AsyncMock(return_value=False))
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://mediahelp.local")
    patch_mediahelp_login(monkeypatch, ns.login)
    monkeypatch.setattr(routes, "notify_mediahelp", ns.notify)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", MagicMock(return_value=True))
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME="admin"))
    return ns


def _fail(ip: str) -> int:
    request = SimpleNamespace(
        client=SimpleNamespace(host=ip),
        headers={},
        form=AsyncMock(return_value={"username": "admin", "password": "wrong"}),
    )
    return asyncio.run(routes.handle_login_access_token(request)).status_code


def _payloads(env: SimpleNamespace) -> list[dict]:
    return [call.args[1] for call in env.notify.await_args_list]


def test_suppressed_failures_get_one_summary_when_the_window_ends(env: SimpleNamespace) -> None:
    assert _fail("203.0.113.1") == 401
    env.clock.now += 30
    assert [_fail("203.0.113.2"), _fail("203.0.113.3")] == [401, 401]
    assert env.notify.await_count == 1

    assert [delay for delay, _callback in env.scheduler.calls] == [570]
    env.clock.now = 1600
    env.scheduler.fire()

    assert env.notify.await_count == 2
    event, summary = env.notify.await_args.args
    assert event == "mediahelp_login_failed"
    assert summary["reason"] == "过去 10 分钟又有 2 次失败（为避免刷屏没有逐条通知），之后没有新的失败。"
    assert "suppressed_failures" not in summary
    assert "username" not in summary
    assert summary["source_tag"] == "Forward 客户端"
    assert env.scheduler.calls == []


def test_a_failure_in_the_next_window_carries_the_count_and_the_summary_stays_quiet(env: SimpleNamespace) -> None:
    _fail("203.0.113.1")
    env.clock.now += 30
    _fail("203.0.113.2")
    _fail("203.0.113.3")

    env.clock.now = 1600
    _fail("203.0.113.4")
    env.scheduler.fire()

    assert env.notify.await_count == 2
    assert _payloads(env)[1]["suppressed_failures"] == 2
    assert env.scheduler.calls == []


def test_a_stale_flush_inside_a_newer_window_waits_for_that_window(env: SimpleNamespace) -> None:
    _fail("203.0.113.1")
    env.clock.now += 30
    _fail("203.0.113.2")

    env.clock.now = 1600
    _fail("203.0.113.3")
    env.clock.now = 1630
    _fail("203.0.113.4")
    env.scheduler.fire()

    assert env.notify.await_count == 2
    assert [delay for delay, _callback in env.scheduler.calls] == [570]
    env.clock.now = 2200
    env.scheduler.fire()

    assert env.notify.await_count == 3
    assert _payloads(env)[2]["reason"].startswith("过去 10 分钟又有 1 次失败")


def test_no_summary_is_scheduled_without_suppressed_failures(env: SimpleNamespace) -> None:
    _fail("203.0.113.1")

    assert env.notify.await_count == 1
    assert env.scheduler.calls == []


def test_summary_keeps_the_source_of_the_suppressed_failures(env: SimpleNamespace) -> None:
    _fail("203.0.113.1")
    marker = set_notify_ctx({"source_tag": "Rex 客户端", "login_via": "rex"})
    try:
        env.clock.now += 30
        _fail("203.0.113.2")
    finally:
        reset_notify_ctx(marker)

    env.clock.now = 1600
    env.scheduler.fire()

    summary = _payloads(env)[1]
    assert (summary["source_tag"], summary["login_via"]) == ("Rex 客户端", "rex")


def test_default_scheduler_needs_a_running_loop_and_says_so() -> None:
    called = []

    async def callback() -> None:
        called.append(True)

    assert login_guard.schedule_on_running_loop(1.0, callback) is False

    async def scenario() -> bool:
        # delay=0：下一轮事件循环就到期，只让出几次，不等真实时间
        scheduled = login_guard.schedule_on_running_loop(0.0, callback)
        for _ in range(5):
            await asyncio.sleep(0)
        return scheduled

    assert asyncio.run(scenario()) is True
    assert called == [True]
