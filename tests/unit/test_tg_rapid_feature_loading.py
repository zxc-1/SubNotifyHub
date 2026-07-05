from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from settings.all import Settings
from tg_bot.app import feature_registry, url_handler_registry
from tg_bot.common import menu
from tg_bot.common.parser_commands import parse_command
from tg_bot.features.mediahelp import handlers as mediahelp_handlers


def _flatten_button_texts(markup: dict[str, Any]) -> list[str]:
    return [str(button.get("text") or "") for row in markup.get("inline_keyboard", []) for button in row]


def test_default_tg_features_include_rapid_module() -> None:
    settings = Settings()

    assert "tg_bot.features.rapid" in settings.TG_BOT_FEATURES


def test_rapid_feature_registers_command_callback_and_url_handler(monkeypatch) -> None:
    monkeypatch.setattr(
        feature_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["tg_bot.features.rapid"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )
    monkeypatch.setattr(
        url_handler_registry,
        "get_settings",
        lambda: SimpleNamespace(
            TG_BOT_FEATURES=["tg_bot.features.rapid"],
            TG_BOT_FEATURES_EXTRA=[],
            TG_BOT_FEATURES_DISABLED=[],
        ),
    )

    command_routes = feature_registry.build_command_routes(
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        args=[],
        arg_text="",
        builtin_register=lambda _reg: None,
    )
    callback_routes = feature_registry.build_callback_routes(builtin_routes=[])
    url_handlers = url_handler_registry.build_url_handlers()

    assert "rapid" in command_routes
    assert any(route.name == "rapid" and route.match("rapid:help") for route in callback_routes)
    assert any(handler.name == "rapid_share_url" and handler.match("https://pan.quark.cn/s/demo") for handler in url_handlers)


def test_main_menu_contains_rapid_first_level_button() -> None:
    markup = menu._kb_main()

    assert "⚡ /rapid 秒传任务" in _flatten_button_texts(markup)


def test_mediahelp_menu_go_rapid_delegates_to_rapid_menu(monkeypatch) -> None:
    calls: list[tuple[int, int, int | None]] = []
    answers: list[tuple[str, str]] = []

    async def _fake_answer_callback(cb_id: str, text: str) -> None:
        answers.append((cb_id, text))

    async def _fake_send_rapid_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None:
        calls.append((chat_id, user_id, edit_message_id))

    monkeypatch.setattr(mediahelp_handlers, "tg_answer_callback", _fake_answer_callback)
    monkeypatch.setattr(
        mediahelp_handlers,
        "_rapid_handlers_module",
        lambda: SimpleNamespace(send_rapid_menu=_fake_send_rapid_menu),
        raising=False,
    )

    asyncio.run(
        mediahelp_handlers.process_menu_callback(
            {
                "id": "cb-rapid",
                "data": f"{mediahelp_handlers._menu_cb_prefix()}go:rapid",
                "message": {"message_id": 501, "chat": {"id": 1001, "type": "private"}},
                "from": {"id": 2002},
            }
        )
    )

    assert answers == [("cb-rapid", "")]
    assert calls == [(1001, 2002, 501)]


def test_rapid_command_is_accepted_by_parser_whitelist() -> None:
    parsed = parse_command("/rapid https://pan.quark.cn/s/demo dir=12345")

    assert parsed == {
        "kind": "cmd",
        "cmd": "rapid",
        "args": ["https://pan.quark.cn/s/demo", "dir=12345"],
    }
