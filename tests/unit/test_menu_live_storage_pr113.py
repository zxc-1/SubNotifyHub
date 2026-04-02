from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MENU_PATH = ROOT / "tg_bot/common/menu.py"


def _load_menu_with_fake_storage_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
    )

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(APP_VERSION="test")

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async

    storage_module = ModuleType("tg_bot.storage")
    storage_module.__path__ = []  # type: ignore[attr-defined]
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "ask"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(MENU="menu:")

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module.__file__ = str(MENU_PATH)
    menu_module.__package__ = "tg_bot.common"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.storage": storage_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.menu": menu_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(MENU_PATH.read_text(encoding="utf-8"), str(MENU_PATH), "exec"), menu_module.__dict__)
    return menu_module, storage_module


def test_menu_lixian_keyboard_uses_live_storage_module(monkeypatch) -> None:
    menu_module, storage_module = _load_menu_with_fake_storage_modules(monkeypatch)

    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "direct"

    kb = asyncio.run(menu_module._kb_lixian(123))

    assert kb["inline_keyboard"][2][0]["text"] == "🧭 提交前选目录：❌"


def test_menu_source_does_not_keep_static_storage_helper_import() -> None:
    source = MENU_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import get_lixian_dir_pick_mode" not in source
