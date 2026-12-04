"""setWebhook 的日志不能带出 webhook 路径里的 secret；发给 Telegram 的 URL 保持原样。"""

from __future__ import annotations

import contextlib
import logging
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

from core.task_registry import TaskRegistry
from ports import task_registry as task_registry_port
from tg_bot.infra import webhook_setup

_SECRET = "Zq9-webhook-secret-7f3a"


@pytest_asyncio.fixture(autouse=True)
async def _task_registry(monkeypatch: pytest.MonkeyPatch):
    # 没响应时 ensure_webhook 会排一个后台重试；用例结束时像服务退出一样关掉 task_registry，把它取消掉
    registry = TaskRegistry()
    monkeypatch.setattr(task_registry_port, "_REG", registry)
    yield
    await registry.shutdown(timeout=1)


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


def _record_text(record: logging.LogRecord) -> str:
    return f"{record.getMessage()} {vars(record)!r}"


def _settings(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "TG_BOT_MODE": "webhook",
        "TG_BOT_INBOUND_ENABLED": True,
        "TG_BOT_WEBHOOK_URL": "",
        "TG_BOT_WEBHOOK_BASE_URL": "https://bot.example.test/hooks/",
        "TG_BOT_WEBHOOK_SECRET": _SECRET,
        "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


_RESPONSES = [
    pytest.param({"ok": True}, id="success"),
    pytest.param(None, id="no_response"),
    pytest.param({"ok": False, "description": "Bad Request: bad webhook"}, id="failed"),
]

_URL_SETTINGS = [
    pytest.param({}, "https://bot.example.test/hooks/tg/webhook/" + _SECRET, id="base_plus_secret"),
    pytest.param(
        {"TG_BOT_WEBHOOK_URL": f"https://bot.example.test/tg/webhook/{_SECRET}?token={_SECRET}#{_SECRET}", "TG_BOT_WEBHOOK_SECRET": ""},
        f"https://bot.example.test/tg/webhook/{_SECRET}?token={_SECRET}#{_SECRET}",
        id="explicit_full_url",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("resp", _RESPONSES)
@pytest.mark.parametrize(("overrides", "expected_url"), _URL_SETTINGS)
async def test_set_webhook_logs_never_contain_secret(monkeypatch: pytest.MonkeyPatch, resp: Any, overrides: dict, expected_url: str) -> None:
    sent: list[dict[str, Any]] = []

    async def _fake_tg_call_json(method: str, **kwargs: Any) -> Any:
        sent.append({"method": method, **dict(kwargs.get("json_payload") or {})})
        return resp

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: _settings(**overrides))
    monkeypatch.setattr(webhook_setup, "tg_call_json", _fake_tg_call_json)

    with _capture("tg_bot.infra.webhook_setup") as records:
        await webhook_setup.ensure_webhook()

    assert sent == [{"method": "setWebhook", "url": expected_url}]
    assert records, "setWebhook 结果必须留一条日志"
    for record in records:
        text = _record_text(record)
        assert _SECRET not in text
    assert any("bot.example.test" in _record_text(record) for record in records), "打码后仍应保留主机名便于排障"


@pytest.mark.asyncio
async def test_set_webhook_log_survives_unparseable_url(monkeypatch: pytest.MonkeyPatch) -> None:
    bad_url = f"https://[bad-host/tg/webhook/{_SECRET}"

    async def _fake_tg_call_json(method: str, **kwargs: Any) -> Any:
        del method, kwargs
        return {"ok": False, "description": "Bad Request: invalid url"}

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: _settings(TG_BOT_WEBHOOK_URL=bad_url))
    monkeypatch.setattr(webhook_setup, "tg_call_json", _fake_tg_call_json)

    with _capture("tg_bot.infra.webhook_setup") as records:
        await webhook_setup.ensure_webhook()

    assert records
    assert all(_SECRET not in _record_text(record) for record in records)
