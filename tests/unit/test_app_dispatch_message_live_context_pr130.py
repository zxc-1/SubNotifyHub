from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatch_message as message_module


def test_dispatch_message_process_uses_passed_context(monkeypatch) -> None:
    seen: dict[str, object] = {}

    async def _authorize_message_user(*, chat_id: int, user_id: int, chat_type: str, settings):
        seen["settings"] = settings
        return True

    async def _dispatch_message_payload(*, update_id: str, text: str, **kwargs):
        seen["payload"] = (update_id, text)

    monkeypatch.setattr(message_module, "emit_message_audit_logs", lambda **_kwargs: None)
    monkeypatch.setattr(message_module, "enrich_message_text", lambda **kwargs: kwargs["text"])
    monkeypatch.setattr(message_module, "authorize_message_user", _authorize_message_user)
    monkeypatch.setattr(message_module, "_handle_document_message", lambda **_kwargs: _async_return(False))
    monkeypatch.setattr(message_module, "_handle_pending_rule_input", lambda **_kwargs: _async_return(False))
    monkeypatch.setattr(message_module, "dispatch_message_payload", _dispatch_message_payload)

    ctx_settings = SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77")
    asyncio.run(
        message_module.process_message_update(
            update={
                "update_id": 9,
                "message": {
                    "message_id": 3,
                    "chat": {"id": 123, "type": "private"},
                    "from": {"id": 77},
                    "text": "hello",
                },
            },
            ctx=SimpleNamespace(update_id="ctx-9", settings=ctx_settings),
        )
    )

    assert seen["settings"] is ctx_settings
    assert seen["payload"] == ("ctx-9", "hello")


def test_dispatch_message_source_uses_plain_context_contract() -> None:
    source = Path(message_module.__file__).read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "from tg_bot.common.context import UpdateContext" in source
    assert "parser_module" not in source


async def _async_return(value):
    return value
