from __future__ import annotations

import asyncio
from pathlib import Path

import tg_bot.app.dispatch_message as message_module


def test_dispatch_message_command_and_text_routes_follow_owner_names(monkeypatch) -> None:
    calls: list[tuple[str, tuple, dict]] = []

    async def _command_v2(*args, **kwargs):
        calls.append(("command", args, kwargs))

    async def _text_v2(*args, **kwargs):
        calls.append(("text", args, kwargs))

    monkeypatch.setattr(
        message_module,
        "parse_incoming_message",
        lambda text: {"kind": "cmd", "cmd": "/run", "args": ["abc"], "arg_text": "abc"} if text.startswith("/") else {},
    )
    monkeypatch.setattr(message_module, "handle_command", _command_v2)
    monkeypatch.setattr(message_module, "handle_text", _text_v2)

    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-1",
            msg={"message_id": 1},
            text="/run abc",
            chat_id=101,
            user_id=202,
            chat_type="private",
        )
    )
    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-2",
            msg={"message_id": 2},
            text="hello",
            chat_id=303,
            user_id=404,
            chat_type="private",
        )
    )

    assert calls[0] == (
        "command",
        (),
        {"chat_id": 101, "user_id": 202, "chat_type": "private", "cmd": "run", "args": ["abc"], "arg_text": "abc"},
    )
    assert calls[1][0] == "text"
    assert calls[1][2]["chat_id"] == 303
    assert calls[1][2]["user_id"] == 404
    assert calls[1][2]["chat_type"] == "private"
    assert calls[1][2]["parsed"] == {}


def test_dispatch_message_source_uses_plain_router_contract() -> None:
    source = Path(message_module.__file__).read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "parser_module" not in source
