from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MESSAGE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


def _load_dispatch_message_with_fake_parser_modules(monkeypatch):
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
    return message_module, parser_module, command_router_module, text_router_module


def test_dispatch_message_routes_follow_live_parser_module(monkeypatch) -> None:
    message_module, parser_module, command_router_module, text_router_module = _load_dispatch_message_with_fake_parser_modules(monkeypatch)

    calls: list[tuple[str, dict]] = []

    async def _command_v2(*args, **kwargs):
        calls.append(("command", kwargs))

    async def _text_v2(*args, **kwargs):
        calls.append(("text", kwargs))

    parser_module.parse_incoming_text = lambda _text: {"kind": "cmd", "cmd": "run", "args": ["live"], "arg_text": "live"}
    command_router_module.handle_command = _command_v2
    text_router_module.handle_text = _text_v2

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
    message_module, parser_module, _command_router_module, text_router_module = _load_dispatch_message_with_fake_parser_modules(monkeypatch)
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

    parser_module.parse_incoming_message = lambda _text: _Parsed()
    text_router_module.handle_text = _text_v2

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


def test_dispatch_message_source_does_not_keep_static_parser_import() -> None:
    source = MESSAGE_PATH.read_text(encoding="utf-8")

    assert "from ..common.parser import parse_incoming_text" not in source
