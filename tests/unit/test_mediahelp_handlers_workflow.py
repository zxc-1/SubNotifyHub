from __future__ import annotations

import asyncio

import tg_bot.features.mediahelp as mediahelp
import tg_bot.features.mediahelp.handlers as handlers
from tg_bot.app.feature_registry import CommandRegistry


def test_mediahelp_workflow_trace_exposes_detail_actions_without_forcing_fake_serial_flow() -> None:
    result = handlers.build_mediahelp_workflow_trace()

    assert result["route"] == "mediahelp_menu"
    assert result["steps"] == ["menu", "detail"]
    assert result["detail_actions"] == ["change_default_dir", "execute"]
    assert set(result) == {"route", "steps", "detail_actions"}


def test_mediahelp_sub_command_passes_registered_user_id(monkeypatch) -> None:
    calls: list[tuple[int, int]] = []

    async def _fake_handle_cmd_sub(chat_id: int, user_id: int = 0) -> None:
        calls.append((chat_id, user_id))

    monkeypatch.setattr(mediahelp, "handle_cmd_sub", _fake_handle_cmd_sub)

    reg = CommandRegistry()
    mediahelp.register_commands(
        reg,
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        args=[],
        arg_text="",
    )

    asyncio.run(reg.routes["sub"]())

    assert calls == [(1001, 2002)]
