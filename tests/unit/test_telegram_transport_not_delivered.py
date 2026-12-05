"""Telegram 传输层标出「确定没送达」的失败：只有这类失败重发不会造成重复消息。"""

from __future__ import annotations

from typing import Any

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
        httpx.WriteError("broken pipe while writing the request", request=_REQUEST),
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


class _ScriptCaller:
    """按顺序返回预设结果；元素是异常就抛出。"""

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps)
        self.methods: list[str] = []

    async def call_json(self, method, *, params=None, files=None):  # type: ignore[no-untyped-def]
        del params, files
        self.methods.append(method)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


_SENT = {"ok": True, "result": {"message_id": 1}, "_status": 200}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        pytest.param({"ok": False, "description": "ReadTimeout: read timed out", "_status": 0, "_delivery_unknown": True}, id="read_phase"),
        pytest.param({"ok": False, "description": "Bad Gateway", "_status": 502, "_delivery_unknown": True}, id="5xx"),
        pytest.param({"ok": False, "description": "origin timeout", "_status": 524, "_delivery_unknown": True}, id="proxy_5xx"),
    ],
)
async def test_delivery_unknown_result_raises_instead_of_permanent_failure(result: dict) -> None:
    exc = await _raised(_ScriptCaller(result))

    assert exc.not_delivered is False
    assert result["description"] in str(exc)


@pytest.mark.asyncio
async def test_connect_retries_exhausted_result_is_retryable_not_delivered() -> None:
    exc = await _raised(_ScriptCaller({"ok": False, "description": "ConnectError: refused", "_status": 0, "_not_sent": True}))

    assert exc.not_delivered is True
    assert "ConnectError" in str(exc)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        pytest.param({"ok": False, "error_code": 400, "description": "Bad Request: chat not found", "_status": 400}, id="4xx"),
        pytest.param(None, id="no_token"),
    ],
)
async def test_permanent_failures_still_return_false(result: Any) -> None:
    ok, err, status = await TelegramTransport(_ScriptCaller(result)).send_message(chat_id="1", text="hello")

    assert ok is False
    assert status == (400 if result else 0)
    assert err


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"ok": False, "description": "ConnectError: refused", "_status": 0, "_not_sent": True}, id="connect_exhausted"),
        pytest.param({"ok": False, "error_code": 429, "description": "Too Many Requests", "_status": 429, "parameters": {"retry_after": 5}}, id="429"),
        pytest.param(httpx.ConnectError("refused", request=_REQUEST), id="connect_exc"),
    ],
)
async def test_failure_after_an_earlier_part_was_sent_is_never_resent(failure: Any) -> None:
    # 同一条通知前面的图片/分段已经发出去了：整条重发会把已经发出去的部分再发一遍。
    transport = TelegramTransport(_ScriptCaller(_SENT, failure))
    assert (await transport.send_photo_url(chat_id="1", photo_url="https://img.example/poster.jpg", caption="海报"))[0] is True

    with pytest.raises(RetryableNotifyError) as exc_info:
        await transport.send_message(chat_id="1", text="剩下的文字")

    assert exc_info.value.not_delivered is False
    assert "已经发出去" in str(exc_info.value)


async def _bot_caller_raises(monkeypatch: pytest.MonkeyPatch, handler) -> tuple[RetryableNotifyError, list[httpx.Request]]:  # type: ignore[no-untyped-def]
    from unittest.mock import AsyncMock

    import integrations.telegram_client as telegram

    requests: list[httpx.Request] = []

    def _record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    monkeypatch.setattr(telegram, "_compute_backoff", lambda attempt, backoff: 0.0)
    monkeypatch.setattr(telegram, "get_telegram_limiter", lambda: type("Limiter", (), {"wait": AsyncMock()})())
    async with httpx.AsyncClient(transport=httpx.MockTransport(_record)) as client:
        monkeypatch.setattr(telegram, "get_http_client", AsyncMock(return_value=client))
        exc = await _raised(telegram.TelegramBotCaller(token="synthetic-token"))
    return exc, requests


@pytest.mark.asyncio
async def test_real_caller_read_timeout_sends_once_and_reports_delivery_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def _lost_receipt(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("receipt lost", request=request)

    exc, requests = await _bot_caller_raises(monkeypatch, _lost_receipt)

    assert len(requests) == 1
    assert exc.not_delivered is False


@pytest.mark.asyncio
async def test_real_caller_connect_failures_report_not_delivered(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    exc, requests = await _bot_caller_raises(monkeypatch, _refused)

    assert len(requests) == 3
    assert exc.not_delivered is True
