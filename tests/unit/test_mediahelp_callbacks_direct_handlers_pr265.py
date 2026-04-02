from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/mediahelp/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_mediahelp_callbacks_follow_live_handlers_instead_of_service(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    mediahelp_pkg = _make_package("tg_bot.features.mediahelp")

    stale_service = ModuleType("stale_mediahelp_service")
    stale_service.process_menu_callback = object()

    live_handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    live_callback = object()
    live_handlers.process_menu_callback = live_callback

    callbacks = ModuleType("tg_bot.features.mediahelp.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.mediahelp"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.service", stale_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.callbacks", callbacks)
    mediahelp_pkg.service = stale_service

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)

    assert callbacks.process_menu_callback is live_callback


def test_mediahelp_callbacks_source_no_longer_keeps_service_module_helper() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.mediahelp.service")' not in source
    assert "def _service_module" not in source
    assert 'import_module("tg_bot.features.mediahelp.handlers")' in source
