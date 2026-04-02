from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/http_other/views.py"


def _load_http_other_views_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    parse = ModuleType("tg_bot.features.http_other.http_other_parse")
    parse._render_summary_text = object()
    parse._render_preview_text = object()
    parse._render_plan_text = object()

    ui = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui._build_summary_keyboard = object()
    ui._build_preview_keyboard = object()
    ui._build_plan_keyboard = object()

    views = ModuleType("tg_bot.features.http_other.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.http_other"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other.http_other_parse", parse)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other.http_other_ui", ui)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other.views", views)

    source = VIEWS_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(VIEWS_PATH), "exec"), views.__dict__)
    return views, parse, ui


def test_http_other_views_exports_follow_live_modules(monkeypatch) -> None:
    views, parse, ui = _load_http_other_views_with_fake_modules(monkeypatch)
    source = VIEWS_PATH.read_text(encoding="utf-8")

    new_render = object()
    new_keyboard = object()

    parse._render_summary_text = new_render
    ui._build_summary_keyboard = new_keyboard

    assert "from .http_other_parse import (" not in source
    assert "from .http_other_ui import (" not in source
    assert views._render_summary_text is new_render
    assert views._build_summary_keyboard is new_keyboard
    assert "_render_summary_text" in views.__all__
    assert "_build_summary_keyboard" in views.__all__
