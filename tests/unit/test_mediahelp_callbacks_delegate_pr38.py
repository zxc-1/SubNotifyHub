from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/mediahelp/callbacks.py"


def _load_mediahelp_callbacks_with_fake_handlers(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.process_menu_callback = object()

    callbacks = ModuleType("tg_bot.features.mediahelp.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.mediahelp"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.handlers", handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.callbacks", callbacks)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    return callbacks, handlers


def test_mediahelp_callbacks_follow_live_handlers_exports(monkeypatch) -> None:
    callbacks, handlers = _load_mediahelp_callbacks_with_fake_handlers(monkeypatch)

    new_callback = object()
    handlers.process_menu_callback = new_callback

    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from .handlers import process_menu_callback" not in callbacks_source
    assert "from . import handlers" not in callbacks_source
    assert 'import_module("tg_bot.features.mediahelp.handlers")' in callbacks_source
    assert callbacks.process_menu_callback is new_callback
