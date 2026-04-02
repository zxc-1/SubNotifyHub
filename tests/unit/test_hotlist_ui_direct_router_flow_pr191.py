from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tg_bot/features/hotlist/ui.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_ui_uses_direct_live_router_flow_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hotlist_pkg = _make_package("tg_bot.features.hotlist")

    stale_ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")
    stale_ui_handlers.handle_hotlist_callback = "stale-callback"

    live_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    live_flow.handle_hotlist_callback = "live-callback"

    ui = ModuleType("tg_bot.features.hotlist.ui")
    ui.__file__ = str(UI_PATH)
    ui.__package__ = "tg_bot.features.hotlist"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui_handlers": stale_ui_handlers,
        "tg_bot.features.hotlist.ui_router_flow": live_flow,
        "tg_bot.features.hotlist.ui": ui,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    hotlist_pkg.ui_handlers = stale_ui_handlers
    hotlist_pkg.ui_router_flow = live_flow

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), ui.__dict__)

    assert ui.handle_hotlist_callback == "live-callback"


def test_hotlist_ui_source_does_not_keep_ui_handlers_helper_for_callback_export() -> None:
    source = UI_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.ui_handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
