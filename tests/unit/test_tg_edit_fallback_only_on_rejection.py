"""TG 机器人改消息失败时，只有 Telegram 明确拒绝（4xx）才改发一条新消息。

以前编辑返回任何非 ok 结果都会接着改发新消息；5xx、限流或结果不明时编辑可能已经生效，
用户会看到两条一样的内容。现在这些情况不发新消息、返回 None（调用方按「没确认更新」处理），打一条中文告警。

外部副作用只有 Telegram：替换 _tg_call_json_ordered / tg_send_message；判断和回退走真实代码。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

import pytest

from tg_bot.infra import telegram_api

_OK = {"ok": True, "result": True, "_status": 200}
_BAD_GATEWAY = {"ok": False, "description": "Bad Gateway", "_status": 502}
_RATE_LIMITED = {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 5", "parameters": {"retry_after": 5}, "_status": 429}
_CANT_EDIT = {"ok": False, "error_code": 400, "description": "Bad Request: message can't be edited", "_status": 400}
_NOT_FOUND = {"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found", "_status": 400}


def _fake_telegram(monkeypatch: pytest.MonkeyPatch, results: dict[str, dict[str, Any] | None]) -> tuple[list[str], list[tuple[int, str]]]:
    calls: list[str] = []
    sent: list[tuple[int, str]] = []

    async def fake_call(_chat_id: int, method: str, **_kwargs: Any) -> dict[str, Any] | None:
        calls.append(method)
        result = results[method]
        return None if result is None else dict(result)

    async def fake_send(chat_id: int, text: Any, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append((chat_id, str(text)))

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", fake_call)
    monkeypatch.setattr(telegram_api, "tg_send_message", fake_send)
    return calls, sent


_KB = {"inline_keyboard": [[{"text": "ok", "callback_data": "x"}]]}
_EDITS: dict[str, tuple[Callable[..., Any], tuple[str, ...]]] = {
    "edit_message": (lambda: telegram_api.tg_edit_message(42, 9, "hello"), ("editMessageText",)),
    "edit_message_kb": (lambda: telegram_api.tg_edit_message_kb(42, 9, "hello", reply_markup=_KB), ("editMessageText",)),
    "edit_message_caption_kb": (lambda: telegram_api.tg_edit_message_caption_kb(42, 9, "hello", reply_markup=_KB), ("editMessageCaption",)),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("unclear", [_BAD_GATEWAY, _RATE_LIMITED, None], ids=["5xx", "429", "no_response"])
@pytest.mark.parametrize("edit", sorted(_EDITS))
async def test_an_unclear_edit_result_does_not_send_a_new_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, edit: str, unclear: dict[str, Any] | None
) -> None:
    # 5xx、没有响应：编辑可能已经生效；429：再发新消息也会被限流。都不改发新消息，免得用户看到两条
    calls, sent = _fake_telegram(monkeypatch, {"editMessageText": unclear, "editMessageCaption": unclear})
    run, expected_calls = _EDITS[edit]

    with caplog.at_level(logging.WARNING):
        result = await run()

    assert result is None
    assert sent == []
    assert tuple(calls) == expected_calls
    assert any("编辑结果不明" in r.getMessage() and "没有改发新消息" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", ["edit_message", "edit_message_kb"])
async def test_a_rejected_text_edit_with_an_unclear_caption_edit_does_not_send_a_new_message(monkeypatch: pytest.MonkeyPatch, edit: str) -> None:
    # 改文字被拒（可能是图片消息），改说明又 5xx：说明可能已经改了
    calls, sent = _fake_telegram(monkeypatch, {"editMessageText": _CANT_EDIT, "editMessageCaption": _BAD_GATEWAY})

    result = await _EDITS[edit][0]()

    assert result is None
    assert sent == []
    assert calls == ["editMessageText", "editMessageCaption"]


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", ["edit_message", "edit_message_kb"])
async def test_an_edit_rejected_by_telegram_still_sends_a_new_message(monkeypatch: pytest.MonkeyPatch, edit: str) -> None:
    # 文字、说明都被明确拒绝（消息删了或改不了）：用户看不到更新，改发一条新消息
    calls, sent = _fake_telegram(monkeypatch, {"editMessageText": _NOT_FOUND, "editMessageCaption": _NOT_FOUND})

    result = await _EDITS[edit][0]()

    assert result is True
    assert sent == [(42, "hello")]
    assert calls == ["editMessageText", "editMessageCaption"]


@pytest.mark.asyncio
async def test_a_caption_edit_rejected_by_telegram_still_sends_a_new_message(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, sent = _fake_telegram(monkeypatch, {"editMessageCaption": _NOT_FOUND})

    result = await telegram_api.tg_edit_message_caption_kb(42, 9, "hello", reply_markup=_KB)

    assert result is True
    assert sent == [(42, "hello")]
    assert calls == ["editMessageCaption"]


@pytest.mark.asyncio
async def test_a_caption_edit_that_raises_does_not_send_a_new_message(monkeypatch: pytest.MonkeyPatch) -> None:
    # 改文字被拒、改说明时调用直接抛异常：请求可能已经到了 Telegram，结果说不准
    calls, sent = _fake_telegram(monkeypatch, {"editMessageText": _CANT_EDIT})

    async def raising_call(_chat_id: int, method: str, **_kwargs: Any) -> dict[str, Any] | None:
        calls.append(method)
        if method == "editMessageCaption":
            raise RuntimeError("outbox closed")
        return dict(_CANT_EDIT)

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", raising_call)

    assert await telegram_api.tg_edit_message(42, 9, "hello") is None
    assert sent == []
    assert calls == ["editMessageText", "editMessageCaption"]


@pytest.mark.asyncio
async def test_a_caption_edit_on_a_text_message_edits_the_text_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    # 「不是图片消息」类的拒绝：改文字，不发新消息
    no_caption = {"ok": False, "error_code": 400, "description": "Bad Request: there is no caption in the message to edit", "_status": 400}
    calls, sent = _fake_telegram(monkeypatch, {"editMessageCaption": no_caption, "editMessageText": _OK})

    assert await telegram_api.tg_edit_message_caption_kb(42, 9, "hello", reply_markup=_KB) is True
    assert sent == []
    assert calls == ["editMessageCaption", "editMessageText"]


@pytest.mark.asyncio
async def test_a_successful_edit_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, sent = _fake_telegram(monkeypatch, {"editMessageText": _OK})

    assert await telegram_api.tg_edit_message(42, 9, "hello") is True
    assert sent == [] and calls == ["editMessageText"]
