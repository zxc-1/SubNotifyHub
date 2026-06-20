from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_ensure_webhook_treats_string_false_inbound_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import webhook_setup

    calls: list[str] = []
    settings = SimpleNamespace(
        TG_BOT_MODE="webhook",
        TG_BOT_INBOUND_ENABLED="false",
        TG_BOT_WEBHOOK_URL="https://bot.example/hook",
        TG_BOT_WEBHOOK_BASE_URL="",
        TG_BOT_WEBHOOK_SECRET="",
        TG_BOT_WEBHOOK_DROP_PENDING_UPDATES=False,
    )

    async def fake_tg_call_json(method: str, **_kwargs: Any) -> dict[str, Any]:
        calls.append(method)
        return {"ok": True}

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: settings)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake_tg_call_json)

    await webhook_setup.ensure_webhook()

    assert calls == []


@pytest.mark.asyncio
async def test_ensure_webhook_respects_string_false_drop_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import webhook_setup

    captured: dict[str, Any] = {}
    settings = SimpleNamespace(
        TG_BOT_MODE="webhook",
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_WEBHOOK_URL="https://bot.example/hook",
        TG_BOT_WEBHOOK_BASE_URL="",
        TG_BOT_WEBHOOK_SECRET="",
        TG_BOT_WEBHOOK_DROP_PENDING_UPDATES="false",
    )

    async def fake_tg_call_json(_method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: settings)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake_tg_call_json)

    await webhook_setup.ensure_webhook()

    assert captured["json_payload"] == {"url": "https://bot.example/hook"}


@pytest.mark.asyncio
async def test_ensure_webhook_reads_retry_config_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from settings.timeouts import TimeoutCategory
    from tg_bot.infra import webhook_setup

    captured: dict[str, Any] = {}
    seen_timeout_categories: list[TimeoutCategory] = []

    async def fake_tg_call_json(_method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True}

    settings = SimpleNamespace(
        TG_BOT_MODE="webhook",
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_WEBHOOK_URL="https://bot.example/hook",
        TG_BOT_WEBHOOK_BASE_URL="",
        TG_BOT_WEBHOOK_SECRET="",
        TG_BOT_WEBHOOK_DROP_PENDING_UPDATES=False,
    )

    monkeypatch.setattr(webhook_setup, "get_settings", lambda: settings)
    monkeypatch.setattr(webhook_setup, "tg_call_json", fake_tg_call_json)
    monkeypatch.setattr(
        webhook_setup,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=8, backoff=(0.0, 0.75)),
    )
    monkeypatch.setattr(
        webhook_setup,
        "get_timeout",
        lambda category: seen_timeout_categories.append(category) or 7.5,
    )

    await webhook_setup.ensure_webhook()

    assert captured["max_attempts"] == 8
    assert captured["backoff"] == (0.0, 0.75)
    assert seen_timeout_categories == [TimeoutCategory.TG_API]
    assert captured["timeout"] == 7.5
