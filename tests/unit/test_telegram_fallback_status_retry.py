from __future__ import annotations

import pytest

from notifier.errors import RetryableNotifyError
from notifier.telegram.telegram_fallback_caller import LocalTelegramFallbackCaller
from notifier.telegram.telegram_transport import TelegramTransport


class _FakeTelegramResponse:
    status_code = 429
    text = ""

    def json(self) -> dict:
        return {
            "ok": False,
            "error_code": 429,
            "description": "Too Many Requests: retry later",
            "parameters": {"retry_after": 3},
        }


class _FakeHttpClient:
    async def post(self, *_args, **_kwargs):
        return _FakeTelegramResponse()


@pytest.mark.asyncio
async def test_local_fallback_status_makes_telegram_429_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    import core.http

    async def fake_get_http_client():
        return _FakeHttpClient()

    monkeypatch.setattr(core.http, "get_http_client", fake_get_http_client)
    transport = TelegramTransport(LocalTelegramFallbackCaller("token"))

    with pytest.raises(RetryableNotifyError) as exc_info:
        await transport.send_message(chat_id="123", text="hello")

    assert exc_info.value.retry_after == 3.0
