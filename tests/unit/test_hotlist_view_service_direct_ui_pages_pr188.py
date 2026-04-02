from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/hotlist/views.py"
SERVICE_PATH = ROOT / "tg_bot/features/hotlist/service.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_views_and_service_use_direct_live_ui_pages_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hotlist_pkg = _make_package("tg_bot.features.hotlist")

    stale_ui = ModuleType("stale_ui")
    stale_ui.is_douban_hotlist_url = "stale-match"
    stale_ui.show_hotlist_preview = "stale-preview"

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    live_ui_pages.is_douban_hotlist_url = "live-match"
    live_ui_pages.show_hotlist_preview = "live-preview"

    live_commands = ModuleType("tg_bot.features.hotlist.commands")
    live_commands.handle_cmd_hotlist = object()
    live_commands.handle_cmd_hotlist_builtin = object()
    live_commands.handle_cmd_hotlist_add = object()
    live_commands.handle_cmd_hotlist_del = object()
    live_commands.handle_cmd_hotlist_ignores = object()
    live_commands.handle_cmd_hotlist_ignore = object()
    live_commands.handle_cmd_hotlist_unignore = object()
    live_commands.handle_cmd_hotlist_subs = object()

    views = ModuleType("tg_bot.features.hotlist.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.hotlist"

    service = ModuleType("tg_bot.features.hotlist.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.hotlist"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui": stale_ui,
        "tg_bot.features.hotlist.ui_pages": live_ui_pages,
        "tg_bot.features.hotlist.commands": live_commands,
        "tg_bot.features.hotlist.views": views,
        "tg_bot.features.hotlist.service": service,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    hotlist_pkg.ui = stale_ui
    hotlist_pkg.ui_pages = live_ui_pages
    hotlist_pkg.commands = live_commands

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)

    assert views.is_douban_hotlist_url == "live-match"
    assert views.show_hotlist_preview == "live-preview"
    assert service.is_douban_hotlist_url == "live-match"


def test_hotlist_view_service_sources_do_not_keep_ui_facade_helper() -> None:
    views_source = VIEWS_PATH.read_text(encoding="utf-8")
    service_source = SERVICE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.ui")' not in views_source
    assert 'import_module("tg_bot.features.hotlist.ui")' not in service_source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in views_source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in service_source
