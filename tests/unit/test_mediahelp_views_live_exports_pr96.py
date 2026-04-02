from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/mediahelp/views.py"


def _load_views_module_with_fake_package(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]

    ui = ModuleType("tg_bot.features.mediahelp.ui")
    ui.kb_back_to_link = object()

    views = ModuleType("tg_bot.features.mediahelp.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.mediahelp"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp.ui", ui)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp.views", views)

    source = VIEWS_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(VIEWS_PATH), "exec"), views.__dict__)
    return views, ui


def test_mediahelp_views_runtime_export_follows_live_ui_module(monkeypatch) -> None:
    views, ui = _load_views_module_with_fake_package(monkeypatch)

    new_kb_back_to_link = object()
    ui.kb_back_to_link = new_kb_back_to_link

    assert views.kb_back_to_link is new_kb_back_to_link
    assert "kb_back_to_link" in views.__all__
