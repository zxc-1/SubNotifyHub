from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from tg_bot.infra.telegram_api_adapter import TelegramBotApiAdapter

pytestmark = pytest.mark.asyncio


async def test_rapid_send_has_one_physical_request_when_telegram_receipt_is_lost(monkeypatch):
    import integrations.telegram_client as telegram
    from tg_bot.infra import outbox

    attempts = []

    def request(req):
        attempts.append(req)
        raise httpx.ReadTimeout("receipt lost", request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
        monkeypatch.setattr(telegram, "get_http_client", AsyncMock(return_value=client))
        monkeypatch.setattr(telegram, "get_telegram_limiter", lambda: type("Limiter", (), {"wait": AsyncMock()})())
        monkeypatch.setattr(outbox.OUTBOX, "_enabled", lambda: False)
        result = await TelegramBotApiAdapter().send_message_once(1001, "completed", token="synthetic-token")

    assert len(attempts) == 1
    assert "botsynthetic-token/sendMessage" in str(attempts[0].url)
    assert result is None
