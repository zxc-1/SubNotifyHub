from __future__ import annotations

import types
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

import core.plugins.loader as plugin_loader_module
from core.bootstrap import create_app
from core.exceptions.base import ConfigurationError
from settings.runtime import reload_settings, set_settings


def test_plugin_bootstrap_flow_runs_register_router_startup_and_shutdown(monkeypatch) -> None:
    plugin_module = types.SimpleNamespace()
    plugin_module.PLUGIN_API_VERSION = 1
    trace: dict[str, Any] = {
        "register_calls": 0,
        "startup_calls": 0,
        "shutdown_calls": 0,
        "router_hits": 0,
        "startup_seen_app": None,
        "startup_seen_settings": None,
        "shutdown_seen_app": None,
        "shutdown_seen_settings": None,
    }

    def register(registry, *, app=None, settings=None):
        trace["register_calls"] += 1

        router = APIRouter(prefix="/plugin-bootstrap-test")

        @router.get("/ping")
        async def ping() -> dict[str, Any]:
            trace["router_hits"] += 1
            return {"ok": True, "register_calls": trace["register_calls"]}

        registry.add_router(router, api_only=False)

        @registry.on_startup
        async def startup_hook(*, app=None, settings=None):
            trace["startup_calls"] += 1
            trace["startup_seen_app"] = app
            trace["startup_seen_settings"] = settings
            app.state.plugin_bootstrap_trace = trace

        @registry.on_shutdown
        async def shutdown_hook(*, app=None, settings=None):
            trace["shutdown_calls"] += 1
            trace["shutdown_seen_app"] = app
            trace["shutdown_seen_settings"] = settings

    plugin_module.register = register

    original_import_module = plugin_loader_module.importlib.import_module

    def fake_import_module(name: str, package: str | None = None):
        if name == "tests.fake_integration_plugin_bootstrap":
            return plugin_module
        return original_import_module(name, package)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_integration_plugin_bootstrap")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    set_settings(None)
    reload_settings()

    app = create_app()
    assert app.state.loaded_plugins == ["tests.fake_integration_plugin_bootstrap"]

    with TestClient(app) as client:
        response = client.get("/plugin-bootstrap-test/ping")

        assert response.status_code == 200
        assert response.json() == {"ok": True, "register_calls": 1}
        assert client.app.state.plugin_bootstrap_trace is trace
        assert trace["register_calls"] == 1
        assert trace["startup_calls"] == 1
        assert trace["router_hits"] == 1
        assert trace["startup_seen_app"] is client.app
        assert trace["startup_seen_settings"] is not None

    assert trace["shutdown_calls"] == 1
    assert trace["shutdown_seen_app"] is app
    assert trace["shutdown_seen_settings"] is not None


def test_plugin_bootstrap_flow_required_plugin_failure_exposes_runtime_policy_fields(monkeypatch) -> None:
    original_import_module = plugin_loader_module.importlib.import_module

    def fake_import_module(name: str, package: str | None = None):
        if name == "tests.fake_required_plugin_bootstrap_failure":
            raise RuntimeError("required plugin exploded")
        return original_import_module(name, package)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_required_plugin_bootstrap_failure")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    set_settings(None)
    reload_settings()

    with pytest.raises(ConfigurationError) as exc_info:
        create_app()

    exc = exc_info.value
    assert exc.error_code == "cfg.plugin.required_failed"
    assert exc.category == "configuration"
    assert exc.context["error_code"] == "cfg.plugin.required_failed"
    assert exc.context["error_category"] == "configuration"
    assert exc.context["error_class"] == "真故障异常"
    assert exc.context["handling_semantics"] == "fail-fast"
    assert exc.context["failure_stage"] == "plugin_bootstrap"
