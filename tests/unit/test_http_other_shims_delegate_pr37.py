from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/http_other/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/http_other/handlers.py"


def _load_http_other_shims_with_fake_usecase(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    usecase = ModuleType("tg_bot.features.http_other.http_other_usecase")
    usecase.HTTP_OTHER_CB_PREFIX = object()
    usecase.process_http_other_callback = object()
    usecase.send_http_other_summary = object()

    callbacks = ModuleType("tg_bot.features.http_other.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.http_other"

    handlers = ModuleType("tg_bot.features.http_other.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.http_other"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_usecase", usecase)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.callbacks", callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.handlers", handlers)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    return callbacks, handlers, usecase


def test_http_other_shims_follow_live_usecase_exports(monkeypatch) -> None:
    callbacks, handlers, usecase = _load_http_other_shims_with_fake_usecase(monkeypatch)

    new_prefix = object()
    new_callback = object()
    new_summary = object()

    usecase.HTTP_OTHER_CB_PREFIX = new_prefix
    usecase.process_http_other_callback = new_callback
    usecase.send_http_other_summary = new_summary

    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from .service import HTTP_OTHER_CB_PREFIX, process_http_other_callback" not in callbacks_source
    assert "from .service import send_http_other_summary" not in handlers_source
    assert "from . import service" not in callbacks_source
    assert "from . import service" not in handlers_source
    assert 'import_module("tg_bot.features.http_other.service")' not in callbacks_source
    assert 'import_module("tg_bot.features.http_other.service")' not in handlers_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in callbacks_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in handlers_source

    assert callbacks.HTTP_OTHER_CB_PREFIX is new_prefix
    assert callbacks.process_http_other_callback is new_callback
    assert handlers.send_http_other_summary is new_summary
