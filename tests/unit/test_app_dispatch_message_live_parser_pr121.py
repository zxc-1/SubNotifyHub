from __future__ import annotations

import asyncio
from pathlib import Path

import tg_bot.app.dispatch_message as message_module

MESSAGE_PATH = Path(message_module.__file__)


def test_dispatch_message_routes_follow_owner_parser_seam(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    async def _command_v2(*args, **kwargs):
        calls.append(("command", kwargs))

    async def _text_v2(*args, **kwargs):
        calls.append(("text", kwargs))

    monkeypatch.setattr(
        message_module,
        "parse_incoming_message",
        lambda _text: {"kind": "cmd", "cmd": "run", "args": ["live"], "arg_text": "live"},
    )
    monkeypatch.setattr(message_module, "handle_command", _command_v2)
    monkeypatch.setattr(message_module, "handle_text", _text_v2)

    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-live",
            msg={"message_id": 1},
            text="live parser input",
            chat_id=11,
            user_id=22,
            chat_type="private",
        )
    )

    assert calls == [
        (
            "command",
            {"chat_id": 11, "user_id": 22, "chat_type": "private", "cmd": "run", "args": ["live"], "arg_text": "live"},
        )
    ]


def test_dispatch_message_text_route_keeps_structured_parser_message_with_legacy_fallback(monkeypatch) -> None:
    calls: list[dict] = []

    async def _text_v2(*args, **kwargs):
        calls.append(kwargs["parsed"])

    class _Parsed:
        kind = "url_sets"
        offline_urls = ["magnet:?xt=urn:btih:structured"]
        http_other_ctx = {}
        hint_text = None
        hint_text_raw = None
        wp_path_id = None
        tmdb_id = None
        season = None
        telegra_urls = []
        share_urls = []
        hdhive_urls = []
        http_other_urls = []

        def to_legacy_dict(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(message_module, "parse_incoming_message", lambda _text: _Parsed())
    monkeypatch.setattr(message_module, "handle_text", _text_v2)

    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-structured",
            msg={"message_id": 9},
            text="structured parser payload",
            chat_id=77,
            user_id=88,
            chat_type="private",
        )
    )

    assert calls == [
        {
            "kind": "url_sets",
            "share_urls": [],
            "telegra_urls": [],
            "offline_urls": ["magnet:?xt=urn:btih:structured"],
            "hdhive_urls": [],
            "http_other_urls": [],
            "http_other_ctx": {},
        }
    ]


def test_dispatch_message_source_uses_plain_owner_contract() -> None:
    source = MESSAGE_PATH.read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "parser_module" not in source
    assert "from tg_bot.common import parser as parser_module" not in source
    assert 'getattr(parser_module, "parse_incoming_message", None)' not in source
    assert "def parse_incoming_message(*args, **kwargs):" not in source
    assert "from tg_bot.common.parser import parse_incoming_message" in source
