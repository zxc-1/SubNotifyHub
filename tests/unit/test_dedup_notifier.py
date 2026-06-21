from __future__ import annotations

import sys
from types import ModuleType

import pytest

from services.dedup.services.notifier import DedupNotifier


@pytest.mark.asyncio
async def test_dedup_notifier_passes_injected_telegram_settings_to_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[dict[str, object]] = []
    sent_texts: list[str] = []

    class _TelegramNotifier:
        def __init__(self, settings=None):  # type: ignore[no-untyped-def]
            created.append(
                {
                    "token": getattr(settings, "TG_BOT_TOKEN", None),
                    "chat_id": getattr(settings, "TG_CHAT_ID", None),
                }
            )

        async def send(self, content):  # type: ignore[no-untyped-def]
            sent_texts.append(content.text)

    fake_telegram = ModuleType("notifier.telegram")
    fake_telegram.TelegramNotifier = _TelegramNotifier
    monkeypatch.setitem(sys.modules, "notifier.telegram", fake_telegram)

    notifier = DedupNotifier(telegram_token="token-injected", telegram_chat_id="chat-injected")

    assert await notifier._send_telegram("hello") is True
    assert created == [{"token": "token-injected", "chat_id": "chat-injected"}]
    assert sent_texts == ["hello"]
