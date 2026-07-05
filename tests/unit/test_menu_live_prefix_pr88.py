from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MENU_PATH = ROOT / "tg_bot/common/menu.py"


def _load_menu_with_fake_prefix_modules(monkeypatch):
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
    return menu_module, prefixes_module


def test_menu_prefix_export_follows_live_prefix_module(monkeypatch) -> None:
    menu_module, prefixes_module = _load_menu_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(MENU="menu_new:")

    assert menu_module._MENU_CB_PREFIX == "menu_new:"


def test_menu_keyboards_follow_live_prefix_module(monkeypatch) -> None:
    menu_module, prefixes_module = _load_menu_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(MENU="menu_new:")

    main_kb = menu_module._kb_main()
    lixian_kb = asyncio.run(menu_module._kb_lixian(123))
    link_kb = menu_module._kb_link()
    help_kb = menu_module._kb_help()

    assert main_kb["inline_keyboard"][0][0]["callback_data"].startswith("menu_new:")
    assert lixian_kb["inline_keyboard"][0][0]["callback_data"].startswith("menu_new:")
    assert link_kb["inline_keyboard"][0][0]["callback_data"].startswith("menu_new:")
    assert help_kb["inline_keyboard"][0][0]["callback_data"].startswith("menu_new:")


def test_main_menu_and_help_include_crawler_entry(monkeypatch) -> None:
    menu_module, _prefixes_module = _load_menu_with_fake_prefix_modules(monkeypatch)

    main_kb = menu_module._kb_main()
    buttons = [button for row in main_kb["inline_keyboard"] for button in row]

    assert {"text": "🕷 /crawler 采集投递", "callback_data": "menu:go:crawler"} in buttons
    assert "/crawler" in menu_module._help_text()
    assert "/crun" not in menu_module._help_text()


def test_menu_hides_hotlist_entries_when_hotlist_disabled(monkeypatch) -> None:
    menu_module, _prefixes_module = _load_menu_with_fake_prefix_modules(monkeypatch)

    monkeypatch.setattr(
        menu_module,
        "get_settings",
        lambda: SimpleNamespace(APP_VERSION="test", HOTLIST_ENABLED=False),
    )

    assert "/hotlist" not in menu_module._help_text()
    main_kb = menu_module._kb_main()
    buttons = [button for row in main_kb["inline_keyboard"] for button in row]
    assert not any(button.get("callback_data") == "menu:go:hotlist" for button in buttons)


def test_main_menu_text_hides_hotlist_when_hotlist_disabled(monkeypatch) -> None:
    menu_module, _prefixes_module = _load_menu_with_fake_prefix_modules(monkeypatch)
    sent: list[dict[str, object]] = []

    async def _capture_send(chat_id, text, reply_markup=None):  # type: ignore[no-untyped-def]
        sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(
        menu_module,
        "get_settings",
        lambda: SimpleNamespace(APP_VERSION="test", HOTLIST_ENABLED=False),
    )
    monkeypatch.setattr(menu_module, "tg_send_message", _capture_send)

    asyncio.run(menu_module._send_main_menu(1, 2))

    assert sent
    assert "hotlist" not in str(sent[0]["text"]).lower()
    buttons = [button for row in sent[0]["reply_markup"]["inline_keyboard"] for button in row]  # type: ignore[index]
    assert not any(button.get("callback_data") == "menu:go:hotlist" for button in buttons)


def test_menu_source_does_not_freeze_prefix() -> None:
    source = MENU_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "_MENU_CB_PREFIX = CBPrefix.MENU" not in source
