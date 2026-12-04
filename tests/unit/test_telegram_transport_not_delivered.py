"""Telegram 传输层标出「确定没送达」的失败：只有这类失败重发不会造成重复消息。"""

from __future__ import annotations

import httpx
import pytest

from notifier.errors import RetryableNotifyError
from notifier.telegram.telegram_transport import TelegramTransport


class _StatusCaller:
    def __init__(self, status: int) -> None:
        self.status = status

    async def call_json(self, method, *, params=None, files=None):  # type: ignore[no-untyped-def]
        del method, params, files
        return {"ok": False, "description": "upstream", "_status": self.status, "parameters": {"retry_after": 2}}


class _RaisingCaller:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def call_json(self, method, *, params=None, files=None):  # type: ignore[no-untyped-def]
        del method, params, files
        raise self.exc


async def _raised(caller) -> RetryableNotifyError:  # type: ignore[no-untyped-def]
    with pytest.raises(RetryableNotifyError) as exc_info:
        await TelegramTransport(caller).send_message(chat_id="1", text="hello")
    return exc_info.value


@pytest.mark.asyncio
async def test_rate_limited_request_was_not_delivered() -> None:
    exc = await _raised(_StatusCaller(429))

    assert exc.not_delivered is True
    assert exc.retry_after == 2.0


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_server_error_may_have_been_delivered(status: int) -> None:
    assert (await _raised(_StatusCaller(status))).not_delivered is False


_REQUEST = httpx.Request("POST", "https://api.telegram.org/bot/sendMessage")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused", request=_REQUEST),
        httpx.ConnectTimeout("connect timed out", request=_REQUEST),
        httpx.PoolTimeout("pool exhausted", request=_REQUEST),
    ],
)
async def test_failure_before_the_request_left_was_not_delivered(error: BaseException) -> None:
    assert (await _raised(_RaisingCaller(error))).not_delivered is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("read timed out", request=_REQUEST),
        httpx.WriteTimeout("write timed out", request=_REQUEST),
        httpx.ReadError("connection reset", request=_REQUEST),
        TimeoutError(),
        ConnectionResetError(),
    ],
)
async def test_failure_after_sending_may_have_been_delivered(error: BaseException) -> None:
    assert (await _raised(_RaisingCaller(error))).not_delivered is False


def test_plain_retryable_error_defaults_to_unknown_delivery() -> None:
    assert RetryableNotifyError("x").not_delivered is False
    assert RetryableNotifyError("x", not_delivered=True).not_delivered is True
