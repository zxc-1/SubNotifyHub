from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/http_other/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/http_other/handlers.py"


def _load_http_other_shims_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    service = ModuleType("tg_bot.features.http_other.service")
    service.HTTP_OTHER_CB_PREFIX = object()
    service.process_http_other_callback = object()
    service.send_http_other_summary = object()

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
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_usecase", usecase)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.callbacks", callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.handlers", handlers)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    return callbacks, handlers, service, usecase


def test_http_other_shims_follow_live_usecase_instead_of_service(monkeypatch) -> None:
    callbacks, handlers, service, usecase = _load_http_other_shims_with_fake_modules(monkeypatch)

    new_prefix = object()
    new_callback = object()
    new_summary = object()

    usecase.HTTP_OTHER_CB_PREFIX = new_prefix
    usecase.process_http_other_callback = new_callback
    usecase.send_http_other_summary = new_summary

    assert callbacks.HTTP_OTHER_CB_PREFIX is not service.HTTP_OTHER_CB_PREFIX
    assert callbacks.HTTP_OTHER_CB_PREFIX is new_prefix
    assert callbacks.process_http_other_callback is new_callback
    assert handlers.send_http_other_summary is new_summary


def test_http_other_shims_source_no_longer_keeps_service_module_helper() -> None:
    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.http_other.service")' not in callbacks_source
    assert 'import_module("tg_bot.features.http_other.service")' not in handlers_source
    assert "def _service_module" not in callbacks_source
    assert "def _service_module" not in handlers_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in callbacks_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in handlers_source
