from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatch_message as message_module
import tg_bot.app.dispatcher_cb_routes as routes_module

ROUTES_PATH = Path(routes_module.__file__)
MESSAGE_PATH = Path(message_module.__file__)


def test_dispatcher_routes_use_owner_job_prefix_name(monkeypatch) -> None:
    handler = object()

    monkeypatch.setattr(routes_module, "_job_cb_prefix", lambda: "job_new:")
    monkeypatch.setattr(routes_module, "_job_callback_handler", lambda: handler)
    monkeypatch.setattr(routes_module, "prefix_route", lambda prefix, handler, *, name: {"prefix": prefix, "handler": handler, "name": name})
    monkeypatch.setattr(routes_module, "_build_feature_routes", lambda *, builtin_routes: list(builtin_routes))

    routes = routes_module.build_callback_routes()

    assert routes[0]["prefix"] == "job_new:"
    assert routes[0]["handler"] is handler
    assert routes[0]["name"] == "job"


def test_dispatch_message_document_keyboard_uses_owner_file_prefix_name(monkeypatch) -> None:
    edits: list[tuple[int, int, str, object]] = []

    async def _fake_download_tg_file_bytes(**kwargs):
        return b"magnet:?xt=urn:btih:abcdef"

    async def _fake_send_message_ret(chat_id: int, text: str, reply_markup=None):
        return 77

    async def _fake_edit_message_kb(chat_id: int, message_id: int, text: str, reply_markup=None):
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(message_module, "CBPrefix", SimpleNamespace(C115_FILE="115file_new:"))
    monkeypatch.setattr(message_module, "parse_incoming_message", lambda _text: {"kind": "url_sets", "offline_urls": ["magnet:?xt=urn:btih:abcdef"]})
    monkeypatch.setattr(message_module, "_download_tg_file_bytes", _fake_download_tg_file_bytes)
    monkeypatch.setattr(message_module, "tg_send_message_ret", _fake_send_message_ret)
    monkeypatch.setattr(message_module, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(message_module, "SESSION_MANAGER", SimpleNamespace(create=lambda *args, **kwargs: "tok-1"))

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
    assert edits[0][3]["inline_keyboard"][0][0]["callback_data"] == "115file_new:submit:tok-1"
    assert edits[0][3]["inline_keyboard"][0][1]["callback_data"] == "115file_new:cancel:tok-1"


def test_dispatch_message_document_parse_without_offline_urls_does_not_create_submit_session(monkeypatch) -> None:
    edits: list[tuple[int, int, str]] = []
    keyboard_edits: list[object] = []

    async def _fake_download_tg_file_bytes(**kwargs):
        return b"plain text without offline urls"

    async def _fake_send_message_ret(chat_id: int, text: str, reply_markup=None):
        return 77

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edits.append((chat_id, message_id, text))

    async def _fake_edit_message_kb(*args, **kwargs):
        keyboard_edits.append((args, kwargs))

    def _unexpected_create(*args, **kwargs):
        raise AssertionError("empty offline url parse must not create submit session")

    monkeypatch.setattr(message_module, "parse_incoming_message", lambda _text: {"kind": "url_sets", "offline_urls": []})
    monkeypatch.setattr(message_module, "_download_tg_file_bytes", _fake_download_tg_file_bytes)
    monkeypatch.setattr(message_module, "tg_send_message_ret", _fake_send_message_ret)
    monkeypatch.setattr(message_module, "tg_edit_message", _fake_edit_message)
    monkeypatch.setattr(message_module, "tg_edit_message_kb", _fake_edit_message_kb)
    monkeypatch.setattr(message_module, "SESSION_MANAGER", SimpleNamespace(create=_unexpected_create))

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
    assert keyboard_edits == []
    assert edits == [(42, 77, "⚠️ 未识别到可提交的离线链接（magnet/ed2k/thunder）。\n建议：确认链接完整，磁力不要被换行截断。")]


def test_app_dispatcher_sources_do_not_freeze_prefixes() -> None:
    routes_source = ROUTES_PATH.read_text(encoding="utf-8")
    message_source = MESSAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in routes_source
    assert routes_source.count("CBPrefix.JOB") == 1
    assert "dispatch_message_deps" not in message_source
    assert message_source.count("CBPrefix.C115_FILE") == 1
