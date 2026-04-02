from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/hotlist/views.py"


def _load_hotlist_views_with_fake_ui_pages(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages.is_douban_hotlist_url = object()
    ui_pages.show_hotlist_preview = object()

    views = ModuleType("tg_bot.features.hotlist.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.hotlist"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist", hotlist_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist.ui_pages", ui_pages)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.hotlist.views", views)

    source = VIEWS_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(VIEWS_PATH), "exec"), views.__dict__)
    return views, ui_pages


def test_hotlist_views_exports_follow_live_ui_pages(monkeypatch) -> None:
    views, ui_pages = _load_hotlist_views_with_fake_ui_pages(monkeypatch)
    source = VIEWS_PATH.read_text(encoding="utf-8")

    new_match = object()
    new_preview = object()

    ui_pages.is_douban_hotlist_url = new_match
    ui_pages.show_hotlist_preview = new_preview

    assert "from .ui import is_douban_hotlist_url, show_hotlist_preview" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
    assert views.is_douban_hotlist_url is new_match
    assert views.show_hotlist_preview is new_preview
    assert "is_douban_hotlist_url" in views.__all__
    assert "show_hotlist_preview" in views.__all__
