from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_tg_call_reads_retry_config_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_retry_ops

    captured: dict[str, Any] = {}

    async def fake_core_tg_call_json(_method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(telegram_retry_ops, "core_api", SimpleNamespace(_resolve_token=lambda _token: "token"))
    monkeypatch.setattr(telegram_retry_ops, "core_tg_call_json", fake_core_tg_call_json)
    monkeypatch.setattr(
        telegram_retry_ops,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=9, backoff=(0.0, 0.9)),
    )

    await telegram_retry_ops.tg_call("sendMessage", {"chat_id": 42, "text": "hello"})

    assert captured["max_attempts"] == 9
    assert captured["backoff"] == (0.0, 0.9)


@pytest.mark.asyncio
async def test_tg_send_message_ret_uses_tg_api_timeout_and_retry_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_retry_ops, telegram_send_ops

    captured: dict[str, Any] = {}

    async def fake_ordered(_chat_id: int, _method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True, "result": {"message_id": 123}}

    monkeypatch.setattr(
        telegram_send_ops,
        "core_api",
        SimpleNamespace(
            _coerce_text_and_markup=lambda text, reply_markup: (str(text), reply_markup),
            _split_tg_text=lambda text: [str(text)],
            _tg_audit_max_len=lambda: None,
            _needs_html_parse_mode=lambda _text: False,
            _tg_audit_hash=lambda _text: "hash",
            _warn_ignored_html_parse_mode=lambda: None,
            _tg_call_json_ordered=fake_ordered,
        ),
    )
    monkeypatch.setattr(
        telegram_retry_ops,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=9, backoff=(0.0, 0.9)),
    )
    monkeypatch.setattr(telegram_retry_ops, "get_timeout", lambda _category: 7.5)

    message_id = await telegram_send_ops.tg_send_message_ret(42, "hello")

    assert message_id == 123
    assert captured["timeout"] == 7.5
    assert captured["max_attempts"] == 9
    assert captured["backoff"] == (0.0, 0.9)


@pytest.mark.asyncio
async def test_tg_send_photo_ret_uses_tg_api_timeout_and_retry_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_media_ops, telegram_retry_ops

    captured: dict[str, Any] = {}

    async def fake_ordered(_chat_id: int, _method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True, "result": {"message_id": 456}}

    monkeypatch.setattr(
        telegram_media_ops,
        "core_api",
        SimpleNamespace(
            _tg_audit_max_len=lambda: None,
            _tg_audit_hash=lambda _text: "hash",
            _warn_ignored_html_parse_mode=lambda: None,
            _tg_call_json_ordered=fake_ordered,
        ),
    )
    monkeypatch.setattr(
        telegram_retry_ops,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=9, backoff=(0.0, 0.9)),
    )
    monkeypatch.setattr(telegram_retry_ops, "get_timeout", lambda _category: 7.5)

    message_id = await telegram_media_ops.tg_send_photo_ret(42, b"png", caption="hello")

    assert message_id == 456
    assert captured["timeout"] == 7.5
    assert captured["max_attempts"] == 9
    assert captured["backoff"] == (0.0, 0.9)


@pytest.mark.asyncio
async def test_tg_edit_message_kb_uses_tg_api_timeout_and_retry_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_edit_ops, telegram_retry_ops

    captured: dict[str, Any] = {}

    class _EditInput:
        def __init__(self, *, chat_id: int, message_id: int, text: str, reply_markup=None) -> None:
            self.chat_id = chat_id
            self.message_id = message_id
            self.text = text
            self.reply_markup = reply_markup

    async def fake_ordered(_chat_id: int, _method: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(
        telegram_edit_ops,
        "core_api",
        SimpleNamespace(
            _coerce_text_and_markup=lambda text, reply_markup: (str(text), reply_markup),
            _EditMessageInput=_EditInput,
            _needs_html_parse_mode=lambda _text: False,
            _log_edit_audit=lambda *_args, **_kwargs: None,
            _tg_call_json_ordered=fake_ordered,
        ),
    )
    monkeypatch.setattr(
        telegram_retry_ops,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=9, backoff=(0.0, 0.9)),
    )
    monkeypatch.setattr(telegram_retry_ops, "get_timeout", lambda _category: 7.5)

    edit_ok = await telegram_edit_ops.tg_edit_message_kb(42, 99, "hello", reply_markup={"inline_keyboard": []})

    assert edit_ok is True
    assert captured["timeout"] == 7.5
    assert captured["max_attempts"] == 9
    assert captured["backoff"] == (0.0, 0.9)
