from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MESSAGE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


def _load_dispatch_message_with_fake_router_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        step=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    metrics_module = ModuleType("core.metrics")
    metrics_module.metrics = SimpleNamespace(inc=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace()

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_edit_message = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    urls_module = ModuleType("settings.urls")
    urls_module.URLCategory = SimpleNamespace(TELEGRAM_API="telegram")
    urls_module.get_url = lambda _category: "https://example.com"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_FILE="115file:")

    context_module = ModuleType("tg_bot.common.context")
    context_module.UpdateContext = object()

    parser_module = ModuleType("tg_bot.common.parser")
    parser_module.parse_incoming_text = lambda _text: {}

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(create=lambda *args, **kwargs: "tok")

    auth_module = ModuleType("tg_bot.app.auth")
    auth_module._normalize_allowed_user_ids = lambda _raw: set()

    command_router_module = ModuleType("tg_bot.app.command_router")
    command_router_module.handle_command = _noop_async

    dispatch_audit_module = ModuleType("tg_bot.app.dispatch_audit")
    dispatch_audit_module.emit_message_audit_logs = lambda *args, **kwargs: None
    dispatch_audit_module.tg_audit_max_len = lambda: 0
    dispatch_audit_module.tg_audit_trim = lambda text, *_args, **_kwargs: text

    dispatch_text_enrichment_module = ModuleType("tg_bot.app.dispatch_text_enrichment")
    dispatch_text_enrichment_module.enrich_message_text = lambda **kwargs: kwargs.get("text") or ""

    text_router_module = ModuleType("tg_bot.app.text_router")
    text_router_module.handle_text = _noop_async

    message_module = ModuleType("tg_bot.app.dispatch_message")
    message_module.__file__ = str(MESSAGE_PATH)
    message_module.__package__ = "tg_bot.app"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "settings": settings_pkg,
        "core.logging": logging_module,
        "core.metrics": metrics_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "settings.urls": urls_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.context": context_module,
        "tg_bot.common.parser": parser_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.app.auth": auth_module,
        "tg_bot.app.command_router": command_router_module,
        "tg_bot.app.dispatch_audit": dispatch_audit_module,
        "tg_bot.app.dispatch_text_enrichment": dispatch_text_enrichment_module,
        "tg_bot.app.text_router": text_router_module,
        "tg_bot.app.dispatch_message": message_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(MESSAGE_PATH.read_text(encoding="utf-8"), str(MESSAGE_PATH), "exec"), message_module.__dict__)
    return message_module, command_router_module, text_router_module


def test_dispatch_message_command_and_text_routes_follow_live_modules(monkeypatch) -> None:
    message_module, command_router_module, text_router_module = _load_dispatch_message_with_fake_router_modules(monkeypatch)

    calls: list[tuple[str, tuple, dict]] = []

    async def _command_v2(*args, **kwargs):
        calls.append(("command", args, kwargs))

    async def _text_v2(*args, **kwargs):
        calls.append(("text", args, kwargs))

    command_router_module.handle_command = _command_v2
    text_router_module.handle_text = _text_v2
    message_module.parse_incoming_text = lambda text: {"kind": "cmd", "cmd": "/run", "args": ["abc"], "arg_text": "abc"} if text.startswith("/") else {}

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


def test_dispatch_message_parse_incoming_text_override_beats_parser_message_entry(monkeypatch) -> None:
    message_module, _command_router_module, text_router_module = _load_dispatch_message_with_fake_router_modules(monkeypatch)
    seen: list[dict] = []

    async def _text_v2(*args, **kwargs):
        seen.append(kwargs["parsed"])

    parser_module = __import__("sys").modules["tg_bot.common.parser"]
    parser_module.parse_incoming_message = lambda _text: SimpleNamespace(
        kind="url_sets",
        offline_urls=["magnet:?xt=urn:btih:from-parser-message"],
    )
    text_router_module.handle_text = _text_v2
    message_module.parse_incoming_text = lambda _text: {"kind": "url_sets", "offline_urls": ["magnet:?xt=urn:btih:from-override"]}

    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-override",
            msg={"message_id": 3},
            text="override parser seam",
            chat_id=505,
            user_id=606,
            chat_type="private",
        )
    )

    assert seen == [{"kind": "url_sets", "offline_urls": ["magnet:?xt=urn:btih:from-override"]}]


def test_dispatch_message_source_does_not_freeze_command_or_text_router_imports() -> None:
    source = MESSAGE_PATH.read_text(encoding="utf-8")

    assert "from .command_router import handle_command" not in source
    assert "from .text_router import handle_text" not in source
