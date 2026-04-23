from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatch_message as message_module


def test_dispatch_message_document_confirmation_uses_owner_session_manager_name(monkeypatch) -> None:
    edits: list[tuple[int, int, str, object]] = []

    async def _fake_download_tg_file_bytes(**kwargs):
        return b"magnet:?xt=urn:btih:abcdef"

    async def _fake_send_message_ret(chat_id: int, text: str, reply_markup=None):
        return 77

    async def _fake_edit_message_kb(chat_id: int, message_id: int, text: str, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(message_module, "parse_incoming_message", lambda _text: {"kind": "url_sets", "offline_urls": ["magnet:?xt=urn:btih:abcdef"]})
    monkeypatch.setattr(message_module, "_download_tg_file_bytes", _fake_download_tg_file_bytes)
    monkeypatch.setattr(message_module, "tg_send_message_ret", _fake_send_message_ret)
    monkeypatch.setattr(message_module, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(message_module, "SESSION_MANAGER", SimpleNamespace(create=lambda *args, **kwargs: "tok-live"))

    result = asyncio.run(
        message_module._handle_document_message(
            msg={"document": {"file_id": "fid-1", "file_name": "links.txt"}},
            text="",
            chat_id=42,
            user_id=7,
            settings=SimpleNamespace(),
        )
    )

    assert result is True
    assert edits[0][3]["inline_keyboard"][0][0]["callback_data"] == "115file:submit:tok-live"
    assert edits[0][3]["inline_keyboard"][0][1]["callback_data"] == "115file:cancel:tok-live"


def test_dispatch_message_source_uses_plain_session_manager_contract() -> None:
    source = Path(message_module.__file__).read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "from tg_bot.common.session_manager import SESSION_MANAGER" in source
    assert "parser_module" not in source
