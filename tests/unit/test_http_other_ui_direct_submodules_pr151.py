from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tg_bot/features/http_other/http_other_ui.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_http_other_ui_uses_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    http_other_pkg = _make_package("tg_bot.features.http_other")

    stale_const = ModuleType("stale_http_other_const")
    stale_const.HTTP_OTHER_CB_PREFIX = "stale:"
    stale_parse = ModuleType("stale_http_other_parse")
    stale_parse.build_plan_text = lambda *args, **kwargs: ("stale-plan", args, kwargs)

    live_const = ModuleType("tg_bot.features.http_other.http_other_const")
    live_const.HTTP_OTHER_CB_PREFIX = "live:"
    live_parse = ModuleType("tg_bot.features.http_other.http_other_parse")
    live_parse.build_plan_text = lambda *args, **kwargs: ("live-plan", args, kwargs)

    ui = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui.__file__ = str(UI_PATH)
    ui.__package__ = "tg_bot.features.http_other"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_const", live_const)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_parse", live_parse)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_ui", ui)
    http_other_pkg.http_other_const = stale_const
    http_other_pkg.http_other_parse = stale_parse

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), ui.__dict__)

    assert ui.build_plan_text(["https://a"], {0}) == ("live-plan", (["https://a"], {0}), {})
    assert ui.build_plan_keyboard("tok")["inline_keyboard"][0][0]["callback_data"].startswith("live:")


def test_http_other_ui_source_uses_direct_submodules() -> None:
    source = UI_PATH.read_text(encoding="utf-8")

    assert "from . import http_other_parse" not in source
    assert "from . import http_other_const" not in source
    assert 'import_module("tg_bot.features.http_other.http_other_parse")' in source
    assert 'import_module("tg_bot.features.http_other.http_other_const")' in source
