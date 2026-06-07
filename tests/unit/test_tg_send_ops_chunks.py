from __future__ import annotations

import pytest

from tg_bot.infra import telegram_send_ops

pytestmark = pytest.mark.asyncio


async def test_tg_send_message_ret_stops_chunks_when_first_send_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    monkeypatch.setattr(telegram_send_ops.core_api, "_coerce_text_and_markup", lambda text, reply_markup: (str(text), reply_markup))
    monkeypatch.setattr(telegram_send_ops.core_api, "_split_tg_text", lambda _text: ["first", "second"])
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_max_len", lambda: 4096)
    monkeypatch.setattr(telegram_send_ops.core_api, "_needs_html_parse_mode", lambda _chunk: False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_hash", lambda text: f"hash:{text}")
    monkeypatch.setattr(telegram_send_ops.core_api, "_warn_ignored_html_parse_mode", lambda: None)

    async def fake_call(chat_id: int, method: str, *, json_payload: dict[str, object]):
        del method
        calls.append({"chat_id": chat_id, "text": json_payload["text"]})
        return {"ok": False, "description": "first failed"}

    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_call_json_ordered", fake_call)

    result = await telegram_send_ops.tg_send_message_ret(42, "first\nsecond")

    assert result is None
    assert calls == [{"chat_id": 42, "text": "first"}]
