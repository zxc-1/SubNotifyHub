from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tg_bot/features/mediahelp/ui.py"


def _load_mediahelp_ui_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]

    seasons_module = ModuleType("forward_bridge.seasons")
    seasons_module.parse_selected_seasons = lambda value: (False, value or [])

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(MENU="menu:")

    ui_module = ModuleType("tg_bot.features.mediahelp.ui")
    ui_module.__file__ = str(UI_PATH)
    ui_module.__package__ = "tg_bot.features.mediahelp"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.mediahelp": mediahelp_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "forward_bridge": forward_bridge_pkg,
        "forward_bridge.seasons": seasons_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.mediahelp.ui": ui_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), ui_module.__dict__)
    return ui_module, prefixes_module


def test_mediahelp_ui_back_keyboard_follows_live_prefix_module(monkeypatch) -> None:
    ui_module, prefixes_module = _load_mediahelp_ui_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(MENU="menu_new:")

    keyboard = ui_module.kb_back_to_link()

    assert keyboard["inline_keyboard"][0][0]["callback_data"] == "menu_new:go:link"


def test_mediahelp_ui_source_does_not_freeze_prefix() -> None:
    source = UI_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert source.count("CBPrefix.MENU") == 1
