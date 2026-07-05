from __future__ import annotations

import asyncio
from types import SimpleNamespace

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


def test_menu_go_crawler_delegates_to_crawler_panel(monkeypatch) -> None:
    calls: list[dict[str, object]] = []
    answers: list[tuple[str, str]] = []

    async def _answer(cbid: str, text: str) -> None:
        answers.append((cbid, text))

    async def _crawler_panel(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(dict(kwargs))

    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)
    monkeypatch.setattr(
        handlers,
        "_crawler_handlers_module",
        lambda: SimpleNamespace(handle_cmd_crawler=_crawler_panel),
        raising=False,
    )

    ctx = handlers._MenuCallbackContext(
        data="tgm:go:crawler",
        cbid="cb-1",
        chat_id=10,
        user_id=20,
        chat_type="private",
        message_id=30,
        kind="go",
        act="crawler",
        arg="",
    )

    asyncio.run(handlers._handle_menu_go(ctx))

    assert answers == [("cb-1", "")]
    assert calls == [
        {
            "chat_id": 10,
            "user_id": 20,
            "chat_type": "private",
            "text": "",
            "edit_message_id": 30,
        }
    ]
