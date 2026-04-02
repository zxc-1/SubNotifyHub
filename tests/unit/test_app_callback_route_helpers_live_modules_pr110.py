from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
FEATURE_REGISTRY_PATH = ROOT / "tg_bot/app/feature_registry.py"
ROUTES_PATH = ROOT / "tg_bot/app/dispatcher_cb_routes.py"


def _load_feature_registry_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(warn=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        TG_BOT_FEATURES=[],
        TG_BOT_FEATURES_EXTRA=[],
        TG_BOT_FEATURES_DISABLED=[],
    )

    callback_router_module = ModuleType("tg_bot.common.callback_router")
    callback_router_module.Route = dict
    callback_router_module.prefix_route = lambda prefix, handler, *, name: {
        "prefix": prefix,
        "handler": handler,
        "name": name,
        "version": "v1",
    }

    feature_registry_module = ModuleType("tg_bot.app.feature_registry")
    feature_registry_module.__file__ = str(FEATURE_REGISTRY_PATH)
    feature_registry_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "tg_bot.common.callback_router": callback_router_module,
        "tg_bot.app.feature_registry": feature_registry_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(FEATURE_REGISTRY_PATH.read_text(encoding="utf-8"), str(FEATURE_REGISTRY_PATH), "exec"), feature_registry_module.__dict__)
    return feature_registry_module, modules


def _load_dispatcher_cb_routes_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]

    feature_registry_module = ModuleType("tg_bot.app.feature_registry")
    feature_registry_module.build_callback_routes = lambda *, builtin_routes: list(builtin_routes)

    callback_router_module = ModuleType("tg_bot.common.callback_router")
    callback_router_module.prefix_route = lambda prefix, handler, *, name: {
        "prefix": prefix,
        "handler": handler,
        "name": name,
        "version": "v1",
    }

    job_callbacks_module = ModuleType("tg_bot.common.job_callbacks")
    job_callbacks_module.on_job_callback = "job-handler-v1"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(JOB="job:")

    routes_module = ModuleType("tg_bot.app.dispatcher_cb_routes")
    routes_module.__file__ = str(ROUTES_PATH)
    routes_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.app.feature_registry": feature_registry_module,
        "tg_bot.common.callback_router": callback_router_module,
        "tg_bot.common.job_callbacks": job_callbacks_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.app.dispatcher_cb_routes": routes_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(ROUTES_PATH.read_text(encoding="utf-8"), str(ROUTES_PATH), "exec"), routes_module.__dict__)
    return routes_module, modules


def test_feature_registry_callback_registry_uses_live_callback_router_module(monkeypatch) -> None:
    feature_registry_module, modules = _load_feature_registry_with_fake_modules(monkeypatch)

    modules["tg_bot.common.callback_router"].prefix_route = lambda prefix, handler, *, name: {
        "prefix": prefix,
        "handler": handler,
        "name": name,
        "version": "v2",
    }

    registry = feature_registry_module.CallbackRegistry()
    handler = object()
    registry.add_prefix("demo:", handler, name="demo")

    assert registry.routes == [
        {
            "prefix": "demo:",
            "handler": handler,
            "name": "demo",
            "version": "v2",
        }
    ]


def test_dispatcher_cb_routes_uses_live_callback_router_and_job_callback_modules(monkeypatch) -> None:
    routes_module, modules = _load_dispatcher_cb_routes_with_fake_modules(monkeypatch)

    modules["tg_bot.common.callback_router"].prefix_route = lambda prefix, handler, *, name: {
        "prefix": prefix,
        "handler": handler,
        "name": name,
        "version": "v2",
    }
    modules["tg_bot.common.job_callbacks"].on_job_callback = "job-handler-v2"

    routes = routes_module.build_callback_routes()

    assert routes == [
        {
            "prefix": "job:",
            "handler": "job-handler-v2",
            "name": "job",
            "version": "v2",
        }
    ]


def test_callback_route_helper_sources_do_not_keep_static_callback_router_or_job_imports() -> None:
    feature_registry_source = FEATURE_REGISTRY_PATH.read_text(encoding="utf-8")
    routes_source = ROUTES_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.common.callback_router import Route, prefix_route" not in feature_registry_source
    assert "from tg_bot.common.callback_router import prefix_route" not in routes_source
    assert "from tg_bot.common.job_callbacks import on_job_callback" not in routes_source
