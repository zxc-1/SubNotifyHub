from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.dedup.services.notifier import DedupNotifier
from settings import runtime as settings_runtime


@pytest.mark.asyncio
async def test_notifier_reloads_tg_credentials_after_settings_change(monkeypatch: pytest.MonkeyPatch) -> None:
    settings_state = {"token": "", "chat_id": ""}
    sent_messages: list[str] = []

    def fake_get_settings() -> SimpleNamespace:
        return SimpleNamespace(
            TG_BOT_TOKEN=settings_state["token"],
            TG_CHAT_ID=settings_state["chat_id"],
        )

    class _FakeTelegramNotifier:
        async def send(self, content: Any) -> None:
            sent_messages.append(str(content.text))

    import notifier.telegram as telegram_package

    monkeypatch.setattr(settings_runtime, "get_settings", fake_get_settings)
    monkeypatch.setattr(telegram_package, "TelegramNotifier", _FakeTelegramNotifier)

    notifier = DedupNotifier()

    assert await notifier.notify_error("scan", "missing config") is False
    assert sent_messages == []

    settings_state.update(token="token-live", chat_id="42")

    assert await notifier.notify_error("scan", "config reloaded") is True
    assert len(sent_messages) == 1
