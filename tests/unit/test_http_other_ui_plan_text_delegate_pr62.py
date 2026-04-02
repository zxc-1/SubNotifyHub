from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tg_bot/features/http_other/http_other_ui.py"


def _load_http_other_ui_with_fake_parse(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    const_module = ModuleType("tg_bot.features.http_other.http_other_const")
    const_module.HTTP_OTHER_CB_PREFIX = "http_other:"

    parse = ModuleType("tg_bot.features.http_other.http_other_parse")
    parse.build_plan_text = lambda *args, **kwargs: ("plan-v1", args, kwargs)

    ui = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui.__file__ = str(UI_PATH)
    ui.__package__ = "tg_bot.features.http_other"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_const", const_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_parse", parse)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_ui", ui)

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), ui.__dict__)
    return ui, parse


def test_http_other_ui_plan_text_follows_live_parse_module(monkeypatch) -> None:
    ui, parse = _load_http_other_ui_with_fake_parse(monkeypatch)

    parse.build_plan_text = lambda *args, **kwargs: ("plan-v2", args, kwargs)

    assert ui.build_plan_text(["https://a"], {0}) == (
        "plan-v2",
        (["https://a"], {0}),
        {},
    )


def test_http_other_ui_source_does_not_keep_static_plan_text_alias() -> None:
    source = UI_PATH.read_text(encoding="utf-8")

    assert "from .http_other_parse import build_plan_text as _build_plan_text" not in source
    assert "from . import http_other_parse" not in source
    assert 'import_module("tg_bot.features.http_other.http_other_parse")' in source
