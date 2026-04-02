from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/handlers_share.py"


def _load_handlers_share_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    urls_module = ModuleType("settings.urls")
    urls_module.get_115_share_url = lambda sc, code: f"https://115.com/s/{sc}?password={code}"

    share_module = ModuleType("tg_bot.features.share")
    share_module.handle_share_without_tmdb = _noop_async
    share_module.handle_share_link = _noop_async

    pending_module = ModuleType("tg_bot.app.pending_share_pwd")
    pending_module._pending_clear_async = _noop_async
    pending_module._pending_pop_if_valid_async = _noop_async
    pending_module._pending_set_async = _noop_async

    share115_module = ModuleType("integrations.share115")
    share115_module.parse_share_url = lambda _url: ("sc1", "")
    share115_module.pick_share_host_from_url = lambda _url: "115.com"
    share115_module.build_share_url = lambda sc, code, _host=None: f"https://115.com/s/{sc}?password={code}"

    handlers_module = ModuleType("tg_bot.app.handlers_share")
    handlers_module.__file__ = str(MODULE_PATH)
    handlers_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.features": features_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "settings": settings_pkg,
        "integrations": integrations_pkg,
        "core.logging": logging_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "settings.urls": urls_module,
        "tg_bot.features.share": share_module,
        "tg_bot.app.pending_share_pwd": pending_module,
        "integrations.share115": share115_module,
        "tg_bot.app.handlers_share": handlers_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), handlers_module.__dict__)
    return handlers_module, modules


def test_handlers_share_pending_helpers_follow_live_module(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_share_with_fake_modules(monkeypatch)
    calls: list[tuple[str, dict]] = []

    async def _pending_set_v2(chat_id: int, user_id: int, **kwargs):
        calls.append(("set", {"chat_id": chat_id, "user_id": user_id, **kwargs}))

    async def _pending_pop_v2(chat_id: int, user_id: int):
        calls.append(("pop", {"chat_id": chat_id, "user_id": user_id}))
        return {
            "share_code": "sc1",
            "share_host": "115.com",
            "hint_text": "hint",
            "hint_text_raw": "hint raw",
            "season": 3,
        }

    async def _pending_clear_v2(chat_id: int, user_id: int):
        calls.append(("clear", {"chat_id": chat_id, "user_id": user_id}))

    async def _handle_share_v2(**kwargs):
        calls.append(("share", kwargs))

    modules["tg_bot.app.pending_share_pwd"]._pending_set_async = _pending_set_v2
    modules["tg_bot.app.pending_share_pwd"]._pending_pop_if_valid_async = _pending_pop_v2
    modules["tg_bot.app.pending_share_pwd"]._pending_clear_async = _pending_clear_v2
    modules["tg_bot.features.share"].handle_share_without_tmdb = _handle_share_v2

    asyncio.run(
        handlers_module.prepare_pending_password_assist(
            chat_id=1,
            user_id=2,
            share_urls=["https://115.com/s/sc1"],
            hint_text="hint",
            hint_text_raw="hint raw",
            season=3,
        )
    )
    asyncio.run(
        handlers_module.handle_plain_text_pending_password(
            chat_id=1,
            user_id=2,
            text="abcd",
        )
    )

    assert calls == [
        (
            "set",
            {
                "chat_id": 1,
                "user_id": 2,
                "share_code": "sc1",
                "share_host": "115.com",
                "hint_text": "hint",
                "hint_text_raw": "hint raw",
                "season": 3,
            },
        ),
        ("pop", {"chat_id": 1, "user_id": 2}),
        ("clear", {"chat_id": 1, "user_id": 2}),
        (
            "share",
            {
                "chat_id": 1,
                "user_id": 2,
                "share_url": "https://115.com/s/sc1?password=abcd",
                "hint_text": "hint",
                "hint_text_raw": "hint raw",
                "season_hint": 3,
            },
        ),
    ]


def test_handlers_share_source_does_not_keep_static_pending_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .pending_share_pwd import _pending_clear_async, _pending_pop_if_valid_async, _pending_set_async" not in source
