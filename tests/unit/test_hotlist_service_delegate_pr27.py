from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/hotlist/service.py"


def _load_hotlist_service_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    commands = ModuleType("tg_bot.features.hotlist.commands")
    commands.handle_cmd_hotlist = object()
    commands.handle_cmd_hotlist_builtin = object()
    commands.handle_cmd_hotlist_add = object()
    commands.handle_cmd_hotlist_del = object()
    commands.handle_cmd_hotlist_ignores = object()
    commands.handle_cmd_hotlist_ignore = object()
    commands.handle_cmd_hotlist_unignore = object()
    commands.handle_cmd_hotlist_subs = object()

    ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages.is_douban_hotlist_url = object()

    service = ModuleType("tg_bot.features.hotlist.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.hotlist"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist", hotlist_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist.commands", commands)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist.ui_pages", ui_pages)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist.service", service)

    source = SERVICE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(SERVICE_PATH), "exec"), service.__dict__)
    return service, commands, ui_pages


def test_hotlist_service_exports_follow_live_modules(monkeypatch) -> None:
    service, commands, ui_pages = _load_hotlist_service_with_fake_modules(monkeypatch)
    source = SERVICE_PATH.read_text(encoding="utf-8")

    new_handle = object()
    new_url_match = object()

    commands.handle_cmd_hotlist = new_handle
    ui_pages.is_douban_hotlist_url = new_url_match

    assert "from .commands import (" not in source
    assert "from .ui import (" not in source
    assert "from . import commands" not in source
    assert "from . import ui" not in source
    assert 'import_module("tg_bot.features.hotlist.commands")' in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
    assert service.handle_cmd_hotlist is new_handle
    assert service.is_douban_hotlist_url is new_url_match
    assert "handle_cmd_hotlist" in service.__all__
    assert "is_douban_hotlist_url" in service.__all__
