from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/hotlist/views.py"
CALLBACKS_PATH = ROOT / "tg_bot/features/hotlist/callbacks.py"
SERVICE_PATH = ROOT / "tg_bot/features/hotlist/service.py"
UI_ROUTER_PATH = ROOT / "tg_bot/features/hotlist/ui_router.py"
UI_HANDLERS_PATH = ROOT / "tg_bot/features/hotlist/ui_handlers.py"
HANDLERS_PATH = ROOT / "tg_bot/features/hotlist/handlers.py"
UI_PATH = ROOT / "tg_bot/features/hotlist/ui.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _base_hotlist_modules(monkeypatch):
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hotlist_pkg = _make_package("tg_bot.features.hotlist")
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist", hotlist_pkg)
    return sys_modules, hotlist_pkg


def test_hotlist_views_and_callbacks_use_direct_live_submodules(monkeypatch) -> None:
    sys_modules, hotlist_pkg = _base_hotlist_modules(monkeypatch)

    stale_ui = ModuleType("stale_ui")
    stale_ui.is_douban_hotlist_url = "stale-match"
    stale_ui.show_hotlist_preview = "stale-preview"

    stale_ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")

    async def _stale_callback(_cb):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale ui_handlers")

    stale_ui_handlers.handle_hotlist_callback = _stale_callback

    live_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")

    async def _live_callback(cb):  # type: ignore[no-untyped-def]
        return ("live-callback", cb)

    live_flow.handle_hotlist_callback = _live_callback

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    live_ui_pages.is_douban_hotlist_url = "live-match"
    live_ui_pages.show_hotlist_preview = "live-preview"

    views = ModuleType("tg_bot.features.hotlist.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.hotlist"
    callbacks = ModuleType("tg_bot.features.hotlist.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.hotlist"

    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_handlers", stale_ui_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_router_flow", live_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_pages", live_ui_pages)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.views", views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.callbacks", callbacks)
    hotlist_pkg.ui = stale_ui
    hotlist_pkg.ui_handlers = stale_ui_handlers
    hotlist_pkg.ui_router_flow = ModuleType("stale_flow")
    hotlist_pkg.ui_pages = ModuleType("stale_ui_pages")

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)

    assert views.is_douban_hotlist_url == "live-match"
    assert views.show_hotlist_preview == "live-preview"
    assert asyncio.run(callbacks.handle_hotlist_callback({"data": "hotlist:1"})) == (
        "live-callback",
        {"data": "hotlist:1"},
    )


def test_hotlist_service_and_handlers_use_direct_live_commands_submodule(monkeypatch) -> None:
    sys_modules, hotlist_pkg = _base_hotlist_modules(monkeypatch)

    stale_commands = ModuleType("stale_commands")

    async def _stale_handle(*_args):  # type: ignore[no-untyped-def]
        return "stale"

    for name in (
        "handle_cmd_hotlist",
        "handle_cmd_hotlist_add",
        "handle_cmd_hotlist_builtin",
        "handle_cmd_hotlist_del",
        "handle_cmd_hotlist_ignore",
        "handle_cmd_hotlist_ignores",
        "handle_cmd_hotlist_unignore",
        "handle_cmd_hotlist_subs",
    ):
        setattr(stale_commands, name, _stale_handle)

    live_commands = ModuleType("tg_bot.features.hotlist.commands")

    async def _live_handle(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        return f"live:{chat_id}:{user_id}:{chat_type}:{text}"

    for name in (
        "handle_cmd_hotlist",
        "handle_cmd_hotlist_add",
        "handle_cmd_hotlist_builtin",
        "handle_cmd_hotlist_del",
        "handle_cmd_hotlist_ignore",
        "handle_cmd_hotlist_ignores",
        "handle_cmd_hotlist_unignore",
        "handle_cmd_hotlist_subs",
    ):
        setattr(live_commands, name, _live_handle)

    stale_ui = ModuleType("stale_ui")
    stale_ui.is_douban_hotlist_url = "stale-match"

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    live_ui_pages.is_douban_hotlist_url = "live-match"

    service = ModuleType("tg_bot.features.hotlist.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.hotlist"
    handlers = ModuleType("tg_bot.features.hotlist.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.hotlist"

    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.commands", live_commands)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_pages", live_ui_pages)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.service", service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.handlers", handlers)
    hotlist_pkg.commands = stale_commands
    hotlist_pkg.ui = stale_ui
    hotlist_pkg.ui_pages = ModuleType("stale_ui_pages")

    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert service.handle_cmd_hotlist is live_commands.handle_cmd_hotlist
    assert service.is_douban_hotlist_url == "live-match"
    assert asyncio.run(handlers.handle_cmd_hotlist(1, 2, "private", "x")) == "live:1:2:private:x"


def test_hotlist_ui_router_and_ui_handlers_use_direct_live_router_submodules(monkeypatch) -> None:
    sys_modules, hotlist_pkg = _base_hotlist_modules(monkeypatch)

    stale_router = ModuleType("stale_router")
    stale_router.handle_hotlist_callback = "stale-callback"

    flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    flow.handle_hotlist_callback = "live-callback"
    flow.parse_hotlist_callback = "live-parse"
    flow.route_menu_action = "live-route"
    flow.HotlistAction = object()
    flow.HotlistCallbackContext = object()
    flow.HotlistViewState = object()
    flow.handle_receipt_toggle = object()
    flow.load_and_validate_hotlist_payload = object()
    flow.route_subscription_action = object()

    router = ModuleType("tg_bot.features.hotlist.ui_router")
    router.__file__ = str(UI_ROUTER_PATH)
    router.__package__ = "tg_bot.features.hotlist"
    ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")
    ui_handlers.__file__ = str(UI_HANDLERS_PATH)
    ui_handlers.__package__ = "tg_bot.features.hotlist"

    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_router_flow", flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_router", router)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_handlers", ui_handlers)
    hotlist_pkg.ui_router = stale_router
    hotlist_pkg.ui_router_flow = ModuleType("stale_flow")

    exec(compile(UI_ROUTER_PATH.read_text(encoding="utf-8"), str(UI_ROUTER_PATH), "exec"), router.__dict__)
    exec(compile(UI_HANDLERS_PATH.read_text(encoding="utf-8"), str(UI_HANDLERS_PATH), "exec"), ui_handlers.__dict__)

    assert router.handle_hotlist_callback == "live-callback"
    assert router.parse_hotlist_callback == "live-parse"
    assert ui_handlers.handle_hotlist_callback == "live-callback"


def test_hotlist_ui_facade_uses_direct_live_submodules(monkeypatch) -> None:
    sys_modules, hotlist_pkg = _base_hotlist_modules(monkeypatch)

    stale_snapshot = ModuleType("stale_snapshot")
    stale_snapshot.items_from_snapshot = "stale-snapshot"

    stale_ui_format = ModuleType("stale_ui_format")
    stale_ui_format._fmt_rating = "stale-format"

    stale_ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")
    stale_ui_handlers.handle_hotlist_callback = "stale-handler"

    stale_ui_keyboard = ModuleType("stale_ui_keyboard")
    stale_ui_keyboard._build_keyboard = "stale-keyboard"

    stale_ui_pages = ModuleType("stale_ui_pages")
    stale_ui_pages.show_hotlist_preview = "stale-preview"

    snapshot = ModuleType("tg_bot.features.hotlist.snapshot")
    snapshot._items_from_snapshot = "live-private-snapshot"
    snapshot.items_from_snapshot = "live-snapshot"

    ui_format = ModuleType("tg_bot.features.hotlist.ui_format")
    ui_format._fmt_rating = "live-format"
    ui_format._hotlist_item_icon = object()
    ui_format._mk_a = object()
    ui_format._read_flags = object()
    ui_format._render_hotlist_sub_receipt_text = object()

    ui_router_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    ui_router_flow.handle_hotlist_callback = "live-callback"

    ui_keyboard = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    ui_keyboard._build_keyboard = "live-keyboard"

    ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages._owner_chat_id = object()
    ui_pages._render_hotlist_panel_in_message = object()
    ui_pages._render_rules_panel_in_message = object()
    ui_pages.is_douban_hotlist_url = object()
    ui_pages.show_hotlist_add_help = object()
    ui_pages.show_hotlist_builtins_menu = object()
    ui_pages.show_hotlist_config_page = object()
    ui_pages.show_hotlist_menu = object()
    ui_pages.show_hotlist_preview = "live-preview"
    ui_pages.show_hotlist_root = object()
    ui_pages.show_hotlist_rules_hint = object()

    facade = ModuleType("tg_bot.features.hotlist.ui")
    facade.__file__ = str(UI_PATH)
    facade.__package__ = "tg_bot.features.hotlist"

    for name, module in {
        "tg_bot.features.hotlist.snapshot": snapshot,
        "tg_bot.features.hotlist.ui_format": ui_format,
        "tg_bot.features.hotlist.ui_handlers": stale_ui_handlers,
        "tg_bot.features.hotlist.ui_router_flow": ui_router_flow,
        "tg_bot.features.hotlist.ui_keyboard": ui_keyboard,
        "tg_bot.features.hotlist.ui_pages": ui_pages,
        "tg_bot.features.hotlist.ui": facade,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    hotlist_pkg.snapshot = stale_snapshot
    hotlist_pkg.ui_format = stale_ui_format
    hotlist_pkg.ui_handlers = stale_ui_handlers
    hotlist_pkg.ui_router_flow = ModuleType("stale_flow")
    hotlist_pkg.ui_keyboard = stale_ui_keyboard
    hotlist_pkg.ui_pages = stale_ui_pages

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), facade.__dict__)

    assert facade.items_from_snapshot == "live-snapshot"
    assert facade._fmt_rating == "live-format"
    assert facade.handle_hotlist_callback == "live-callback"
    assert facade._build_keyboard == "live-keyboard"
    assert facade.show_hotlist_preview == "live-preview"


def test_hotlist_sources_use_direct_submodule_helpers() -> None:
    views_source = VIEWS_PATH.read_text(encoding="utf-8")
    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    service_source = SERVICE_PATH.read_text(encoding="utf-8")
    ui_router_source = UI_ROUTER_PATH.read_text(encoding="utf-8")
    ui_handlers_source = UI_HANDLERS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")
    ui_source = UI_PATH.read_text(encoding="utf-8")

    assert "from . import ui" not in views_source
    assert "from . import ui" not in callbacks_source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in views_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in callbacks_source

    assert "from . import commands" not in service_source
    assert "from . import ui" not in service_source
    assert 'import_module("tg_bot.features.hotlist.commands")' in service_source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in service_source

    assert "from . import ui_router_flow" not in ui_router_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in ui_router_source

    assert "from . import ui_router" not in ui_handlers_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in ui_handlers_source

    assert "from . import commands" not in handlers_source
    assert 'import_module("tg_bot.features.hotlist.commands")' in handlers_source

    assert "from . import snapshot" not in ui_source
    assert "from . import ui_format" not in ui_source
    assert "from . import ui_handlers" not in ui_source
    assert "from . import ui_router_flow" not in ui_source
    assert "from . import ui_keyboard" not in ui_source
    assert "from . import ui_pages" not in ui_source
    assert 'import_module("tg_bot.features.hotlist.snapshot")' in ui_source
    assert 'import_module("tg_bot.features.hotlist.ui_format")' in ui_source
    assert 'import_module("tg_bot.features.hotlist.ui_handlers")' not in ui_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in ui_source
    assert 'import_module("tg_bot.features.hotlist.ui_keyboard")' in ui_source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in ui_source
