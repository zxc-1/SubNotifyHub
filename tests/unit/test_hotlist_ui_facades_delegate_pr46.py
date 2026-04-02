from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
UI_HANDLERS_PATH = ROOT / "tg_bot/features/hotlist/ui_handlers.py"
UI_ROUTER_PATH = ROOT / "tg_bot/features/hotlist/ui_router.py"


def _load_hotlist_ui_facades(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    ui_router_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    ui_router_flow.HotlistAction = object()
    ui_router_flow.HotlistCallbackContext = object()
    ui_router_flow.HotlistViewState = object()
    ui_router_flow.handle_hotlist_callback = object()
    ui_router_flow.handle_receipt_toggle = object()
    ui_router_flow.load_and_validate_hotlist_payload = object()
    ui_router_flow.parse_hotlist_callback = object()
    ui_router_flow.route_menu_action = object()
    ui_router_flow.route_subscription_action = object()

    ui_router = ModuleType("tg_bot.features.hotlist.ui_router")
    ui_router.__file__ = str(UI_ROUTER_PATH)
    ui_router.__package__ = "tg_bot.features.hotlist"

    ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")
    ui_handlers.__file__ = str(UI_HANDLERS_PATH)
    ui_handlers.__package__ = "tg_bot.features.hotlist"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist", hotlist_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_router_flow", ui_router_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_router", ui_router)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_handlers", ui_handlers)

    exec(compile(UI_ROUTER_PATH.read_text(encoding="utf-8"), str(UI_ROUTER_PATH), "exec"), ui_router.__dict__)
    exec(compile(UI_HANDLERS_PATH.read_text(encoding="utf-8"), str(UI_HANDLERS_PATH), "exec"), ui_handlers.__dict__)
    return ui_handlers, ui_router, ui_router_flow


def test_hotlist_ui_facades_follow_live_router_exports(monkeypatch) -> None:
    ui_handlers, ui_router, ui_router_flow = _load_hotlist_ui_facades(monkeypatch)

    new_callback = object()
    new_parse = object()
    new_route = object()
    ui_router_flow.handle_hotlist_callback = new_callback
    ui_router_flow.parse_hotlist_callback = new_parse
    ui_router_flow.route_menu_action = new_route

    ui_handlers_source = UI_HANDLERS_PATH.read_text(encoding="utf-8")
    ui_router_source = UI_ROUTER_PATH.read_text(encoding="utf-8")

    assert "from .ui_router import handle_hotlist_callback" not in ui_handlers_source
    assert "from .ui_router_flow import (" not in ui_router_source
    assert "from . import ui_router" not in ui_handlers_source
    assert "from . import ui_router_flow" not in ui_router_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in ui_handlers_source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in ui_router_source

    assert ui_handlers.handle_hotlist_callback is new_callback
    assert ui_router.handle_hotlist_callback is new_callback
    assert ui_router.parse_hotlist_callback is new_parse
    assert ui_router.route_menu_action is new_route
