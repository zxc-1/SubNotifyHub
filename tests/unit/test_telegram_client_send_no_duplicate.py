"""发消息类 Telegram 接口：说不准有没有送达时不自动重发，免得群里收到两条一样的通知。

请求可能已经到了 Telegram（5xx、读/写阶段超时或连接中途断开）时只发一次，结果带 ``_delivery_unknown``；
连接都没建起来（ConnectError/ConnectTimeout/PoolTimeout）、代理没建起隧道（ProxyError）、请求没写完（WriteError）或 429 时消息肯定没发出去，照常重试，
重试用完返回带 ``_not_sent`` 的失败结果。getMe/editMessage* 这类重复调用无害的接口保持原来的重试。
"""

from __future__ import annotations

import json
from typing import Any, Callable
from unittest.mock import AsyncMock

import httpx
import pytest

import integrations.telegram_client as telegram

_OK_BODY = {"ok": True, "result": {"message_id": 7}}
# WriteTimeout 不算没发：超时只是不等了，没写完的部分还在 asyncio 的发送缓冲里，关连接前可能照样发完
_MAYBE_DELIVERED_EXC = [httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.RemoteProtocolError]
# ProxyError：HTTP 代理拒绝 CONNECT 或 SOCKS 握手失败，隧道没建起来，请求根本没到 Telegram
_NOT_SENT_EXC = [httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.WriteError, httpx.ProxyError]
_IDEMPOTENT_METHODS = ["getMe", "editMessageText", "setWebhook"]


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "_compute_backoff", lambda attempt, backoff: 0.0)
    monkeypatch.setattr(telegram, "get_telegram_limiter", lambda: type("Limiter", (), {"wait": AsyncMock()})())


async def _call(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response], method: str, **kwargs: Any):
    requests: list[httpx.Request] = []

    def _record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    if "data" not in kwargs and "files" not in kwargs:
        kwargs.setdefault("json_payload", {"chat_id": 1, "text": "入库通知"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(_record)) as client:
        monkeypatch.setattr(telegram, "get_http_client", AsyncMock(return_value=client))
        result = await telegram.tg_call_json(method, token="synthetic-token", max_attempts=3, **kwargs)
    return result, requests


def _raising(exc_type: type[Exception]) -> Callable[[httpx.Request], httpx.Response]:
    def _raise(request: httpx.Request) -> httpx.Response:
        raise exc_type("network failure", request=request)

    return _raise


def _sequence(*responses: httpx.Response) -> Callable[[httpx.Request], httpx.Response]:
    remaining = iter(responses)
    return lambda request: next(remaining)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_send_message_does_not_resend_after_5xx(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    body = {"ok": False, "error_code": status, "description": "Bad Gateway"}
    result, requests = await _call(monkeypatch, _sequence(*[httpx.Response(status, json=body)] * 3), "sendMessage")

    assert len(requests) == 1
    assert isinstance(result, dict)
    assert result["ok"] is False
    assert result["_status"] == status
    assert result["_delivery_unknown"] is True
    assert result["description"] == "Bad Gateway"


@pytest.mark.asyncio
async def test_send_photo_upload_does_not_resend_after_non_json_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    result, requests = await _call(
        monkeypatch,
        _sequence(*[httpx.Response(502, text="<html>502 Bad Gateway</html>")] * 3),
        "sendPhoto",
        data={"chat_id": "1", "caption": "海报"},
        files={"photo": ("poster.jpg", b"jpeg-bytes", "image/jpeg")},
    )

    assert len(requests) == 1
    assert isinstance(result, dict)
    assert result["ok"] is False
    assert result["_status"] == 502
    assert result["_delivery_unknown"] is True
    assert "502 Bad Gateway" in result["description"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_type", _MAYBE_DELIVERED_EXC, ids=lambda t: t.__name__)
@pytest.mark.parametrize("method", ["sendMessage", "sendPhoto", "copyMessage", "forwardMessage"])
async def test_send_methods_do_not_resend_after_maybe_delivered_network_error(monkeypatch: pytest.MonkeyPatch, exc_type: type, method: str) -> None:
    result, requests = await _call(monkeypatch, _raising(exc_type), method)

    assert len(requests) == 1
    assert isinstance(result, dict), "送达不明要返回失败结果，不能是 None"
    assert result["ok"] is False
    assert result["_status"] == 0
    assert result["_delivery_unknown"] is True
    assert exc_type.__name__ in result["description"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_type", _NOT_SENT_EXC, ids=lambda t: t.__name__)
async def test_send_message_retries_when_connection_never_opened(monkeypatch: pytest.MonkeyPatch, exc_type: type) -> None:
    outcomes = iter([exc_type, None])

    def _flaky(request: httpx.Request) -> httpx.Response:
        exc = next(outcomes)
        if exc is not None:
            raise exc("connect failed", request=request)
        return httpx.Response(200, json=_OK_BODY)

    result, requests = await _call(monkeypatch, _flaky, "sendMessage")

    assert len(requests) == 2
    assert result["ok"] is True
    assert "_delivery_unknown" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_type", _NOT_SENT_EXC, ids=lambda t: t.__name__)
async def test_send_message_reports_not_sent_after_connect_retries_exhausted(monkeypatch: pytest.MonkeyPatch, exc_type: type) -> None:
    result, requests = await _call(monkeypatch, _raising(exc_type), "sendMessage")

    assert len(requests) == 3
    assert isinstance(result, dict), "一直连不上 Telegram 时要明确返回「没发出去」，不能是 None"
    assert result["ok"] is False
    assert result["_status"] == 0
    assert result["_not_sent"] is True
    assert "_delivery_unknown" not in result
    assert exc_type.__name__ in result["description"]


@pytest.mark.asyncio
async def test_send_message_waits_retry_after_then_resends_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(telegram.asyncio, "sleep", _fake_sleep)
    rate_limited = httpx.Response(
        429,
        json={"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 3", "parameters": {"retry_after": 3}},
    )

    result, requests = await _call(monkeypatch, _sequence(rate_limited, httpx.Response(200, json=_OK_BODY)), "sendMessage")

    assert len(requests) == 2
    assert result["ok"] is True
    assert sleeps == [3.0]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", _IDEMPOTENT_METHODS)
async def test_idempotent_methods_still_retry_after_5xx(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    bad_gateway = httpx.Response(502, json={"ok": False, "error_code": 502, "description": "Bad Gateway"})

    result, requests = await _call(monkeypatch, _sequence(bad_gateway, httpx.Response(200, json={"ok": True, "result": True})), method)

    assert len(requests) == 2
    assert result["ok"] is True
    assert "_delivery_unknown" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("method", _IDEMPOTENT_METHODS)
async def test_idempotent_methods_still_retry_read_timeouts_and_return_none(monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    result, requests = await _call(monkeypatch, _raising(httpx.ReadTimeout), method)

    assert len(requests) == 3
    assert result is None


def _entity_error() -> httpx.Response:
    return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities: unclosed tag"})


@pytest.mark.asyncio
async def test_parse_mode_fallback_still_resends_without_parse_mode_after_400(monkeypatch: pytest.MonkeyPatch) -> None:
    result, requests = await _call(
        monkeypatch,
        _sequence(_entity_error(), httpx.Response(200, json=_OK_BODY)),
        "sendMessage",
        json_payload={"chat_id": 1, "text": "<b>入库", "parse_mode": "HTML"},
        parse_mode_fallback=True,
    )

    assert len(requests) == 2
    assert "parse_mode" in json.loads(requests[0].content)
    assert "parse_mode" not in json.loads(requests[1].content)
    assert result["ok"] is True


@pytest.mark.asyncio
async def test_parse_mode_fallback_resend_also_stops_after_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    bad_gateway = httpx.Response(502, json={"ok": False, "error_code": 502, "description": "Bad Gateway"})

    result, requests = await _call(
        monkeypatch,
        _sequence(_entity_error(), bad_gateway, bad_gateway),
        "sendMessage",
        json_payload={"chat_id": 1, "text": "<b>入库", "parse_mode": "HTML"},
        parse_mode_fallback=True,
    )

    assert len(requests) == 2
    assert result["_delivery_unknown"] is True


@pytest.mark.parametrize(
    "method",
    [
        "sendMessage",
        "sendPhoto",
        "sendDocument",
        "sendVideo",
        "sendAnimation",
        "sendAudio",
        "sendVoice",
        "sendMediaGroup",
        "sendPoll",
        "sendSticker",
        "copyMessage",
        "copyMessages",
        "forwardMessage",
        "forwardMessages",
        "SENDMESSAGE",
        "/sendMessage",
    ],
)
def test_send_methods_are_classified_as_non_idempotent(method: str) -> None:
    assert telegram.is_tg_send_method(method) is True


@pytest.mark.parametrize(
    "method",
    [
        "sendChatAction",
        "getMe",
        "getUpdates",
        "getFile",
        "setWebhook",
        "deleteWebhook",
        "getWebhookInfo",
        "answerCallbackQuery",
        "editMessageText",
        "editMessageCaption",
        "editMessageReplyMarkup",
        "deleteMessage",
        "setMyCommands",
        "",
    ],
)
def test_other_methods_keep_retrying(method: str) -> None:
    assert telegram.is_tg_send_method(method) is False


@pytest.mark.asyncio
async def test_shared_http_client_stays_on_http1_so_write_error_means_not_sent() -> None:
    # WriteError 记成「没发出去」的前提：HTTP/1.1 下它只会在请求写完之前抛；
    # 开了 HTTP/2，读响应时也会写控制帧（WINDOW_UPDATE 之类），写失败可能发生在请求已经发完之后
    from core.http.clients import _make_client

    client = _make_client()
    try:
        pools = [client._transport] + list(client._mounts.values())
        assert all(getattr(getattr(t, "_pool", None), "_http2", False) is False for t in pools if t is not None), (
            "共享 HTTP 客户端开了 HTTP/2：先重新确认 core/telegram_errors.py 里 TG_NOT_SENT_EXC 的 WriteError 还能不能算没发出去"
        )
    finally:
        await client.aclose()
