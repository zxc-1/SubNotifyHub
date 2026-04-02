from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tg_bot/features/hotlist/ui.py"


def _load_hotlist_ui_facade(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    snapshot = ModuleType("tg_bot.features.hotlist.snapshot")
    snapshot._items_from_snapshot = object()
    snapshot.items_from_snapshot = object()

    ui_format = ModuleType("tg_bot.features.hotlist.ui_format")
    ui_format._fmt_rating = object()
    ui_format._hotlist_item_icon = object()
    ui_format._mk_a = object()
    ui_format._read_flags = object()
    ui_format._render_hotlist_sub_receipt_text = object()

    ui_router_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    ui_router_flow.handle_hotlist_callback = object()

    ui_keyboard = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    ui_keyboard._build_keyboard = object()

    ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages._owner_chat_id = object()
    ui_pages._render_hotlist_panel_in_message = object()
    ui_pages._render_rules_panel_in_message = object()
    ui_pages.is_douban_hotlist_url = object()
    ui_pages.show_hotlist_add_help = object()
    ui_pages.show_hotlist_builtins_menu = object()
    ui_pages.show_hotlist_config_page = object()
    ui_pages.show_hotlist_menu = object()
    ui_pages.show_hotlist_preview = object()
    ui_pages.show_hotlist_root = object()
    ui_pages.show_hotlist_rules_hint = object()

    facade = ModuleType("tg_bot.features.hotlist.ui")
    facade.__file__ = str(UI_PATH)
    facade.__package__ = "tg_bot.features.hotlist"

    modules = {
        "tg_bot.features.hotlist.snapshot": snapshot,
        "tg_bot.features.hotlist.ui_format": ui_format,
        "tg_bot.features.hotlist.ui_router_flow": ui_router_flow,
        "tg_bot.features.hotlist.ui_keyboard": ui_keyboard,
        "tg_bot.features.hotlist.ui_pages": ui_pages,
    }

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist", hotlist_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui", facade)
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), facade.__dict__)
    return facade, modules


def test_hotlist_ui_facade_uses_live_module_exports(monkeypatch) -> None:
    facade, modules = _load_hotlist_ui_facade(monkeypatch)

    new_callback = object()
    new_preview = object()
    new_owner = object()
    new_snapshot = object()
    new_keyboard = object()

    modules["tg_bot.features.hotlist.ui_router_flow"].handle_hotlist_callback = new_callback
    modules["tg_bot.features.hotlist.ui_pages"].show_hotlist_preview = new_preview
    modules["tg_bot.features.hotlist.ui_pages"]._owner_chat_id = new_owner
    modules["tg_bot.features.hotlist.snapshot"].items_from_snapshot = new_snapshot
    modules["tg_bot.features.hotlist.ui_keyboard"]._build_keyboard = new_keyboard

    source = UI_PATH.read_text(encoding="utf-8")

    assert "from .snapshot import _items_from_snapshot, items_from_snapshot" not in source
    assert "from .ui_handlers import handle_hotlist_callback" not in source
    assert "from .ui_router_flow import handle_hotlist_callback" not in source
    assert "from .ui_keyboard import _build_keyboard" not in source
    assert "from .ui_pages import (" not in source
    assert "from .ui_format import (" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source

    assert facade.handle_hotlist_callback is new_callback
    assert facade.show_hotlist_preview is new_preview
    assert facade._owner_chat_id is new_owner
    assert facade.items_from_snapshot is new_snapshot
    assert facade._build_keyboard is new_keyboard
