from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.infra import webhook_setup


@pytest.mark.asyncio
async def test_ensure_webhook_treats_false_string_inbound_flag_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    monkeypatch.setattr(
        webhook_setup,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_MODE="webhook",
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_WEBHOOK_URL="https://example.test/tg/webhook/secret",
            TG_BOT_WEBHOOK_DROP_PENDING_UPDATES=False,
        ),
    )

    async def _unexpected_tg_call_json(*_args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(dict(kwargs))
        raise AssertionError("disabled inbound flag should skip setWebhook")

    monkeypatch.setattr(webhook_setup, "tg_call_json", _unexpected_tg_call_json)

    await webhook_setup.ensure_webhook()

    assert calls == []


@pytest.mark.asyncio
async def test_ensure_webhook_treats_false_string_drop_pending_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    payloads: list[dict[str, object]] = []

    monkeypatch.setattr(
        webhook_setup,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_MODE="webhook",
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_WEBHOOK_URL="https://example.test/tg/webhook/secret",
            TG_BOT_WEBHOOK_DROP_PENDING_UPDATES="false",
        ),
    )

    async def _fake_tg_call_json(*_args, **kwargs):  # type: ignore[no-untyped-def]
        payloads.append(dict(kwargs.get("json_payload") or {}))
        return {"ok": True}

    monkeypatch.setattr(webhook_setup, "tg_call_json", _fake_tg_call_json)

    await webhook_setup.ensure_webhook()

    assert payloads == [{"url": "https://example.test/tg/webhook/secret"}]


@pytest.mark.asyncio
async def test_ensure_webhook_uses_telegram_api_timeout_category(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    monkeypatch.setattr(
        webhook_setup,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_MODE="webhook",
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_WEBHOOK_URL="https://example.test/tg/webhook/secret",
            TG_BOT_WEBHOOK_DROP_PENDING_UPDATES=False,
        ),
    )

    def _fake_timeout(category, *args, **kwargs):  # type: ignore[no-untyped-def]
        del args, kwargs
        seen["category"] = category
        return 9.0

    async def _fake_tg_call_json(*_args, **kwargs):  # type: ignore[no-untyped-def]
        seen["timeout"] = kwargs.get("timeout")
        return {"ok": True}

    monkeypatch.setattr(webhook_setup, "get_timeout", _fake_timeout)
    monkeypatch.setattr(webhook_setup, "tg_call_json", _fake_tg_call_json)

    await webhook_setup.ensure_webhook()

    assert seen == {"category": webhook_setup.TimeoutCategory.TG_API, "timeout": 9.0}
