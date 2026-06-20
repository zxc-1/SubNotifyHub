from __future__ import annotations

from typing import Any

import pytest

from tg_bot.infra import telegram_api


@pytest.mark.asyncio
async def test_tg_edit_message_stops_when_primary_edit_result_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str, dict[str, Any] | None]] = []

    async def fake_call(_chat_id: int, method: str, **kwargs: Any) -> dict[str, Any] | None:
        assert method == "editMessageText"
        assert kwargs["json_payload"]["text"] == "hello"
        return None

    async def fake_send(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append((chat_id, text, reply_markup))

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", fake_call)
    monkeypatch.setattr(telegram_api, "tg_send_message", fake_send)

    await telegram_api.tg_edit_message(42, 9, "hello")

    assert sent == []


@pytest.mark.asyncio
async def test_tg_edit_message_kb_stops_when_primary_edit_result_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    sent: list[tuple[int, str, dict[str, Any] | None]] = []

    async def fake_call(_chat_id: int, method: str, **kwargs: Any) -> dict[str, Any] | None:
        calls.append(method)
        assert method == "editMessageText"
        assert kwargs["json_payload"]["text"] == "hello"
        return None

    async def fake_send(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append((chat_id, text, reply_markup))

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", fake_call)
    monkeypatch.setattr(telegram_api, "tg_send_message", fake_send)

    reply_markup = {"inline_keyboard": [[{"text": "ok", "callback_data": "x"}]]}
    await telegram_api.tg_edit_message_kb(42, 9, "hello", reply_markup=reply_markup)

    assert calls == ["editMessageText"]
    assert sent == []


@pytest.mark.asyncio
async def test_tg_edit_message_kb_tries_caption_before_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    sent: list[tuple[int, str, dict[str, Any] | None]] = []

    async def fake_call(_chat_id: int, method: str, **kwargs: Any) -> dict[str, Any] | None:
        calls.append((method, kwargs["json_payload"]))
        if method == "editMessageText":
            return {"ok": False, "description": "message can't be edited"}
        if method == "editMessageCaption":
            return {"ok": True}
        raise AssertionError(f"unexpected method: {method}")

    async def fake_send(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append((chat_id, text, reply_markup))

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", fake_call)
    monkeypatch.setattr(telegram_api, "tg_send_message", fake_send)

    reply_markup = {"inline_keyboard": [[{"text": "ok", "callback_data": "x"}]]}
    await telegram_api.tg_edit_message_kb(42, 9, "hello", reply_markup=reply_markup)

    assert calls == [
        (
            "editMessageText",
            {
                "chat_id": 42,
                "message_id": 9,
                "text": "hello",
                "disable_web_page_preview": True,
                "reply_markup": reply_markup,
            },
        ),
        (
            "editMessageCaption",
            {
                "chat_id": 42,
                "message_id": 9,
                "caption": "hello",
                "reply_markup": reply_markup,
            },
        ),
    ]
    assert sent == []


@pytest.mark.asyncio
async def test_tg_edit_message_caption_kb_stops_when_caption_edit_result_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    sent: list[tuple[int, str, dict[str, Any] | None]] = []

    async def fake_call(_chat_id: int, method: str, **kwargs: Any) -> dict[str, Any] | None:
        calls.append(method)
        assert method == "editMessageCaption"
        assert kwargs["json_payload"]["caption"] == "hello"
        return None

    async def fake_send(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        sent.append((chat_id, text, reply_markup))

    monkeypatch.setattr(telegram_api, "_tg_call_json_ordered", fake_call)
    monkeypatch.setattr(telegram_api, "tg_send_message", fake_send)

    reply_markup = {"inline_keyboard": [[{"text": "ok", "callback_data": "x"}]]}
    await telegram_api.tg_edit_message_caption_kb(42, 9, "hello", reply_markup=reply_markup)

    assert calls == ["editMessageCaption"]
    assert sent == []
