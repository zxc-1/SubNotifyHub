"""Webhook 模式下 setWebhook 连不上 Telegram 时，要在后台按退避重试，而不是等用户重存配置或重启。

只替换 Telegram HTTP（tg_call_json）和时间/sleep；重试调度、退避、取消都走真实代码。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

from core.task_registry import TaskRegistry
from core.webhook_security import tg_webhook_secret_token
from ports import task_registry as task_registry_port
from tg_bot.infra import webhook_setup

_SECRET = "Zq9-webhook-secret-7f3a"
_TOKEN = "123456:synthetic-bot-token"
_URL = f"https://bot.example.test/tg/webhook/{_SECRET}"
# 配了 TG_BOT_TOKEN 时 setWebhook 带上 secret_token（入站按它校验）
_PAYLOAD = {"url": _URL, "secret_token": tg_webhook_secret_token(_TOKEN, _SECRET)}
_START = 1_800_000_000.0


def _settings(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "TG_BOT_TOKEN": _TOKEN,
        "TG_BOT_MODE": "webhook",
        "TG_BOT_INBOUND_ENABLED": True,
        "TG_BOT_WEBHOOK_URL": "",
        "TG_BOT_WEBHOOK_BASE_URL": "https://bot.example.test",
        "TG_BOT_WEBHOOK_SECRET": _SECRET,
        "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class _FakeClock:
    """sleep 不真等，只记下等了多久并把时钟拨过去。"""

    def __init__(self) -> None:
        self.now = _START
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay
        await asyncio.sleep(0)


class _FakeTelegram:
    """按顺序回放 Telegram 的结果；None 表示没拿到响应（网络不通、超时）。"""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, method: str, **kwargs: Any) -> Any:
        self.calls.append((method, dict(kwargs.get("json_payload") or {})))
        if method != "setWebhook":
            return {"ok": True}
        return self.responses.pop(0) if self.responses else {"ok": True}

    @property
    def methods(self) -> list[str]:
        return [method for method, _payload in self.calls]


@pytest_asyncio.fixture
async def env(monkeypatch: pytest.MonkeyPatch):
    holder = SimpleNamespace(settings=_settings())
    clock = _FakeClock()
    registry = TaskRegistry()
    monkeypatch.setattr(webhook_setup, "get_settings", lambda: holder.settings)
    monkeypatch.setattr(webhook_setup, "_now", clock.time)
    monkeypatch.setattr(webhook_setup, "_sleep", clock.sleep)
    monkeypatch.setattr(webhook_setup, "_retry_task", None)
    monkeypatch.setattr(task_registry_port, "_REG", registry)
    yield SimpleNamespace(holder=holder, clock=clock, registry=registry)
    # 相当于服务退出时的 task_registry 关闭：没跑完的重试一并取消，不留悬挂任务
    await registry.shutdown(timeout=1)


@contextlib.contextmanager
def _capture():
    records: list[logging.LogRecord] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Handler(level=logging.DEBUG)
    base = logging.getLogger("tg_bot.infra.webhook_setup")
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _text(record: logging.LogRecord) -> str:
    return f"{record.getMessage()} {vars(record)!r}"


def _hms(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


async def _wait_retry_done() -> None:
    task = webhook_setup._retry_task
    assert task is not None, "setWebhook 暂时失败后应安排后台重试"
    await asyncio.wait_for(task, timeout=2)


async def _sleep_forever(_delay: float) -> None:
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_startup_failure_keeps_retrying_with_capped_backoff_until_registered(env, monkeypatch: pytest.MonkeyPatch) -> None:
    # Telegram 连不上 7 次，第 8 次才登记成功：退避从 10 秒起翻倍，封顶 5 分钟，每次失败各记一条
    fake = _FakeTelegram(*([None] * 7))
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()
        assert fake.methods == ["setWebhook"], "启动时只同步试一次，重试放到后台，不拖慢启动"
        await _wait_retry_done()

    assert fake.methods == ["setWebhook"] * 8
    assert all(payload == _PAYLOAD for _method, payload in fake.calls)
    delays = [10, 20, 40, 80, 160, 300, 300]
    assert env.clock.sleeps == delays
    warnings = [r for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 7, [r.getMessage() for r in warnings]
    next_at = _START
    for record, delay in zip(warnings, delays, strict=True):
        next_at += delay
        message = record.getMessage()
        assert "Telegram API 无响应" in message
        assert f"{delay} 秒后" in message
        assert _hms(next_at) in message
    assert any(r.levelno == logging.INFO and "设置成功" in r.getMessage() for r in records)
    assert all(_SECRET not in _text(r) for r in records)
    assert all("bot.example.test" in _text(r) for r in warnings), "打码后仍应保留主机名便于排障"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "reason"),
    [
        pytest.param(None, "Telegram API 无响应", id="unreachable"),
        pytest.param({"ok": False, "_status": 502, "description": "Bad Gateway"}, "Telegram 返回 502：Bad Gateway", id="server_error"),
        pytest.param({"ok": False, "_status": 429, "error_code": 429, "description": "Too Many Requests"}, "Telegram 返回 429", id="rate_limited"),
    ],
)
async def test_temporary_failures_are_retried_in_background(env, monkeypatch: pytest.MonkeyPatch, first: Any, reason: str) -> None:
    fake = _FakeTelegram(first)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()
        await _wait_retry_done()

    assert fake.methods == ["setWebhook", "setWebhook"]
    assert env.clock.sleeps == [10]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, warnings
    assert reason in warnings[0]
    assert "建议" in warnings[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resp",
    [
        pytest.param({"ok": False, "_status": 400, "error_code": 400, "description": "Bad Request: bad webhook: HTTPS url must be provided"}, id="bad_url"),
        pytest.param({"ok": False, "_status": 401, "error_code": 401, "description": "Unauthorized"}, id="bad_token"),
    ],
)
async def test_permanent_rejection_is_reported_once_without_retry(env, monkeypatch: pytest.MonkeyPatch, resp: dict) -> None:
    # 地址不对、token 失效这类错误重试也没用：照旧报一条错误，等用户改好配置（保存时会重新登记）
    fake = _FakeTelegram(resp)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()

    assert fake.methods == ["setWebhook"]
    assert webhook_setup._retry_task is None
    assert env.clock.sleeps == []
    errors = [r.getMessage() for r in records if r.levelno == logging.ERROR]
    assert len(errors) == 1, errors
    assert resp["description"] in errors[0]


@pytest.mark.asyncio
async def test_shutdown_cancels_pending_retry(env, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeTelegram(None)
    sleeping = asyncio.Event()

    async def _parked_sleep(delay: float) -> None:
        env.clock.sleeps.append(delay)
        sleeping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)
    monkeypatch.setattr(webhook_setup, "_sleep", _parked_sleep)

    await webhook_setup.ensure_webhook()
    task = webhook_setup._retry_task
    assert task is not None
    await asyncio.wait_for(sleeping.wait(), timeout=2)

    await env.registry.shutdown(timeout=1)

    assert task.cancelled()
    assert fake.methods == ["setWebhook"]
    assert env.clock.sleeps == [10]


@pytest.mark.asyncio
async def test_failure_during_shutdown_does_not_leave_a_dangling_retry(env, monkeypatch: pytest.MonkeyPatch) -> None:
    # 退出流程已经关掉 task_registry 时，再起后台任务就没人回收了：只记一条日志，不重试
    fake = _FakeTelegram(None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)
    await env.registry.shutdown(timeout=1)

    with _capture() as records:
        await webhook_setup.ensure_webhook()

    assert fake.methods == ["setWebhook"]
    assert webhook_setup._retry_task is None
    assert env.clock.sleeps == []
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, warnings
    assert "不再自动重试" in warnings[0]


@pytest.mark.asyncio
async def test_saving_tg_config_again_supersedes_pending_retry(env, monkeypatch: pytest.MonkeyPatch) -> None:
    # 重新保存 TG 配置会马上按新配置登记一次；原来排着的重试作废，同一时刻只有一个重试循环
    fake = _FakeTelegram(None, {"ok": True})
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)
    monkeypatch.setattr(webhook_setup, "_sleep", _sleep_forever)

    await webhook_setup.ensure_webhook()
    stale = webhook_setup._retry_task
    assert stale is not None

    env.holder.settings = _settings(TG_BOT_WEBHOOK_URL="https://new.example.test/hook", TG_BOT_WEBHOOK_SECRET="")
    await webhook_setup.ensure_webhook()
    await asyncio.wait([stale], timeout=2)

    assert stale.cancelled()
    assert fake.calls == [("setWebhook", _PAYLOAD), ("setWebhook", {"url": "https://new.example.test/hook"})]
    assert webhook_setup._retry_task is None


@pytest.mark.asyncio
async def test_switching_webhook_off_cancels_pending_retry(env, monkeypatch: pytest.MonkeyPatch) -> None:
    # 改回 polling / 关掉入站会走 delete_webhook：排着的 setWebhook 重试不能在之后又把 webhook 登记回去
    fake = _FakeTelegram(None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)
    monkeypatch.setattr(webhook_setup, "_sleep", _sleep_forever)

    await webhook_setup.ensure_webhook()
    stale = webhook_setup._retry_task
    assert stale is not None

    await webhook_setup.delete_webhook()
    await asyncio.wait([stale], timeout=2)

    assert stale.cancelled()
    assert fake.methods == ["setWebhook", "deleteWebhook"]


@pytest.mark.asyncio
async def test_each_retry_uses_current_settings(env, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeTelegram(None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    await webhook_setup.ensure_webhook()
    env.holder.settings = _settings(TG_BOT_WEBHOOK_URL="https://moved.example.test/hook", TG_BOT_WEBHOOK_SECRET="")
    await _wait_retry_done()

    assert fake.calls == [("setWebhook", _PAYLOAD), ("setWebhook", {"url": "https://moved.example.test/hook"})]


@pytest.mark.asyncio
async def test_retry_stops_quietly_once_webhook_mode_is_off(env, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeTelegram(None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()
        env.holder.settings = _settings(TG_BOT_MODE="polling")
        await _wait_retry_done()

    assert fake.methods == ["setWebhook"]
    assert env.clock.sleeps == [10]
    warnings = [r.getMessage() for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, warnings


def _no_token_notes(records: list[logging.LogRecord]) -> list[str]:
    return [r.getMessage() for r in records if "没配 TG_BOT_TOKEN" in r.getMessage()]


@pytest.mark.asyncio
async def test_without_a_token_registration_is_tried_once_and_not_retried(env, monkeypatch: pytest.MonkeyPatch) -> None:
    # 没配 token 时 setWebhook 必然失败：以前每 5 分钟重试一次、每次一条告警；现在只记一条说明，不排后台重试
    env.holder.settings = _settings(TG_BOT_TOKEN="")
    fake = _FakeTelegram(None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()

    assert fake.methods == ["setWebhook"]
    assert webhook_setup._retry_task is None
    assert env.clock.sleeps == []
    assert [r for r in records if r.levelno >= logging.WARNING] == []
    notes = _no_token_notes(records)
    assert len(notes) == 1, [r.getMessage() for r in records]
    assert "不自动重试" in notes[0]
    assert all(_SECRET not in _text(r) for r in records)


@pytest.mark.asyncio
async def test_retry_stops_once_the_token_is_removed(env, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeTelegram(None, None, None)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake)

    with _capture() as records:
        await webhook_setup.ensure_webhook()
        env.holder.settings = _settings(TG_BOT_TOKEN="")
        await _wait_retry_done()

    assert fake.methods == ["setWebhook", "setWebhook"]
    assert env.clock.sleeps == [10]
    assert len(_no_token_notes(records)) == 1
