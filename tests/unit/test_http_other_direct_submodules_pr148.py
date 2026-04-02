from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/http_other/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/http_other/handlers.py"
VIEWS_PATH = ROOT / "tg_bot/features/http_other/views.py"
SERVICE_PATH = ROOT / "tg_bot/features/http_other/service.py"
PACKAGE_PATH = ROOT / "tg_bot/features/http_other/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_http_other_shims_use_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    http_other_pkg = _make_package("tg_bot.features.http_other")

    stale_service = ModuleType("stale_http_other_service")
    stale_service.HTTP_OTHER_CB_PREFIX = object()
    stale_service.process_http_other_callback = object()
    stale_service.send_http_other_summary = object()

    stale_usecase = ModuleType("stale_http_other_usecase")
    stale_usecase.HTTP_OTHER_CB_PREFIX = object()
    stale_usecase.process_http_other_callback = object()
    stale_usecase.send_http_other_summary = object()

    live_service = ModuleType("tg_bot.features.http_other.service")
    live_usecase = ModuleType("tg_bot.features.http_other.http_other_usecase")
    live_prefix = object()
    live_callback = object()
    live_summary = object()
    live_service.HTTP_OTHER_CB_PREFIX = live_prefix
    live_service.process_http_other_callback = live_callback
    live_service.send_http_other_summary = live_summary
    live_usecase.HTTP_OTHER_CB_PREFIX = live_prefix
    live_usecase.process_http_other_callback = live_callback
    live_usecase.send_http_other_summary = live_summary

    callbacks = ModuleType("tg_bot.features.http_other.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.http_other"

    handlers = ModuleType("tg_bot.features.http_other.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.http_other"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", live_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_usecase", live_usecase)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.callbacks", callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.handlers", handlers)
    http_other_pkg.service = stale_service
    http_other_pkg.http_other_usecase = stale_usecase

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert callbacks.HTTP_OTHER_CB_PREFIX is live_prefix
    assert callbacks.process_http_other_callback is live_callback
    assert handlers.send_http_other_summary is live_summary


def test_http_other_views_and_service_use_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    http_other_pkg = _make_package("tg_bot.features.http_other")

    stale_parse = ModuleType("stale_http_other_parse")
    stale_parse._render_summary_text = object()
    stale_ui = ModuleType("stale_http_other_ui")
    stale_ui._build_summary_keyboard = object()
    stale_usecase = ModuleType("stale_http_other_usecase")
    stale_usecase.process_http_other_callback = object()

    live_parse = ModuleType("tg_bot.features.http_other.http_other_parse")
    live_render = object()
    live_parse._render_summary_text = live_render

    live_ui = ModuleType("tg_bot.features.http_other.http_other_ui")
    live_keyboard = object()
    live_ui._build_summary_keyboard = live_keyboard

    live_usecase = ModuleType("tg_bot.features.http_other.http_other_usecase")
    live_process = object()
    live_usecase.HTTP_OTHER_CB_PREFIX = object()
    live_usecase.process_http_other_callback = live_process
    live_usecase.send_http_other_summary = object()

    views = ModuleType("tg_bot.features.http_other.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.http_other"

    service = ModuleType("tg_bot.features.http_other.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.http_other"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_parse", live_parse)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_ui", live_ui)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_usecase", live_usecase)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.views", views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", service)
    http_other_pkg.http_other_parse = stale_parse
    http_other_pkg.http_other_ui = stale_ui
    http_other_pkg.http_other_usecase = stale_usecase

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)

    assert views._render_summary_text is live_render
    assert views._build_summary_keyboard is live_keyboard
    assert service.process_http_other_callback is live_process


def test_http_other_package_uses_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")

    stale_callbacks = ModuleType("stale_http_other_callbacks")
    stale_handlers = ModuleType("stale_http_other_handlers")
    stale_service = ModuleType("stale_http_other_service")

    async def _stale_process_http_other_callback(*_args, **_kwargs):
        return "stale-callback"

    async def _stale_send_http_other_summary(*_args, **_kwargs):
        return "stale-summary"

    stale_callbacks.process_http_other_callback = _stale_process_http_other_callback
    stale_handlers.send_http_other_summary = _stale_send_http_other_summary
    stale_service.HTTP_OTHER_CB_PREFIX = "stale-prefix"
    stale_service.process_http_other_callback = _stale_process_http_other_callback
    stale_service.send_http_other_summary = _stale_send_http_other_summary

    live_callbacks = ModuleType("tg_bot.features.http_other.callbacks")
    live_handlers = ModuleType("tg_bot.features.http_other.handlers")
    live_service = ModuleType("tg_bot.features.http_other.service")

    async def _live_process_http_other_callback(*args, **kwargs):
        return {"source": "live-callback", "args": args, "kwargs": kwargs}

    async def _live_send_http_other_summary(*args, **kwargs):
        return {"source": "live-summary", "args": args, "kwargs": kwargs}

    live_callbacks.HTTP_OTHER_CB_PREFIX = "live-prefix"
    live_callbacks.process_http_other_callback = _live_process_http_other_callback

    live_handlers.send_http_other_summary = _live_send_http_other_summary
    live_service.HTTP_OTHER_CB_PREFIX = "stale-live-service-prefix"
    live_service.process_http_other_callback = _stale_process_http_other_callback
    live_service.send_http_other_summary = _stale_send_http_other_summary

    package_module = ModuleType("tg_bot.features.http_other")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.http_other"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.callbacks = stale_callbacks
    package_module.handlers = stale_handlers
    package_module.service = stale_service

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    callback_result = asyncio.run(package_module.process_http_other_callback({"id": 1}))
    summary_result = asyncio.run(
        package_module.send_http_other_summary(
            7,
            9,
            share_urls=["s1"],
            http_other_urls=["u1"],
            http_other_ctx={"u1": "ctx"},
            tmdb_id=11,
            season=2,
            hint_text="hint",
            wp_path_id=13,
        )
    )

    assert package_module.HTTP_OTHER_CB_PREFIX == "live-prefix"
    assert callback_result == {"source": "live-callback", "args": ({"id": 1},), "kwargs": {}}
    assert summary_result == {
        "source": "live-summary",
        "args": (7, 9),
        "kwargs": {
            "share_urls": ["s1"],
            "http_other_urls": ["u1"],
            "http_other_ctx": {"u1": "ctx"},
            "tmdb_id": 11,
            "season": 2,
            "hint_text": "hint",
            "wp_path_id": 13,
        },
    }


def test_http_other_sources_use_direct_submodule_helpers() -> None:
    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")
    views_source = VIEWS_PATH.read_text(encoding="utf-8")
    service_source = SERVICE_PATH.read_text(encoding="utf-8")
    package_source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import service" not in callbacks_source
    assert "from . import service" not in handlers_source
    assert "from . import http_other_parse" not in views_source
    assert "from . import http_other_ui" not in views_source
    assert "from . import http_other_usecase" not in service_source
    assert "from . import callbacks" not in package_source
    assert "from . import handlers" not in package_source
    assert "from . import service" not in package_source

    assert 'import_module("tg_bot.features.http_other.service")' not in callbacks_source
    assert 'import_module("tg_bot.features.http_other.service")' not in handlers_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in callbacks_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in handlers_source
    assert 'import_module("tg_bot.features.http_other.http_other_parse")' in views_source
    assert 'import_module("tg_bot.features.http_other.http_other_ui")' in views_source
    assert 'import_module("tg_bot.features.http_other.http_other_usecase")' in service_source
    assert 'import_module("tg_bot.features.http_other.callbacks")' in package_source
    assert 'import_module("tg_bot.features.http_other.handlers")' in package_source
    assert 'import_module("tg_bot.features.http_other.service")' not in package_source
