from __future__ import annotations

import types

import pytest
from fastapi import FastAPI

from core.plugins import PluginRegistry, load_plugins


class _Settings:
    CONFIG_STRICT = True
    PLUGINS = "tests._fake_plugin_mod"


def test_plugin_register_called(monkeypatch):
    # Build a fake module with register()
    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1
    called = {"ok": False}

    def register(registry: PluginRegistry, *, app=None, settings=None):
        called["ok"] = True
        registry.data["x"] = 1

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._fake_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    loaded = load_plugins(_Settings(), registry=reg, app=None)
    assert loaded == ["tests._fake_plugin_mod"]
    assert called["ok"] is True
    assert reg.data["x"] == 1


def test_plugin_import_failure_does_not_raise_unboundlocalerror(monkeypatch):
    class _ImportFailSettings:
        CONFIG_STRICT = True
        PLUGINS = "tests._missing_plugin"

    import importlib

    def fake_import(name):
        assert name == "tests._missing_plugin"
        raise ImportError("missing plugin")

    monkeypatch.setattr(importlib, "import_module", fake_import)

    with pytest.raises(ImportError, match="missing plugin"):
        load_plugins(_ImportFailSettings(), registry=PluginRegistry(), app=None)


def test_plugin_register_failure_rolls_back_mutated_registry_data(monkeypatch):
    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1

    def register(registry: PluginRegistry, *, app=None, settings=None):
        registry.data["notifiers"]["partial"] = object()
        raise RuntimeError("register exploded after mutating data")

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._partial_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    reg.data["notifiers"] = {"existing": object()}

    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": False, "PLUGINS": "tests._partial_plugin_mod"})(),
        registry=reg,
        app=None,
    )

    assert loaded == []
    assert list(reg.data["notifiers"].keys()) == ["existing"]


def test_plugin_register_failure_rolls_back_data_with_uncopyable_existing_value(monkeypatch):
    class _UncopyableValue:
        def __deepcopy__(self, memo):
            raise AssertionError("registry data values must not require deepcopy")

    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1

    def register(registry: PluginRegistry, *, app=None, settings=None):
        registry.data["notifiers"]["partial"] = object()
        raise RuntimeError("register exploded after mutating uncopyable data")

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._uncopyable_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    existing_value = _UncopyableValue()
    existing_bucket = {"existing": existing_value}
    reg.data["notifiers"] = existing_bucket

    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": False, "PLUGINS": "tests._uncopyable_plugin_mod"})(),
        registry=reg,
        app=None,
    )

    assert loaded == []
    assert reg.data["notifiers"] is existing_bucket
    assert reg.data["notifiers"]["existing"] is existing_value
    assert "partial" not in reg.data["notifiers"]


def test_plugin_register_failure_restores_existing_bucket_identity_after_rebind(monkeypatch):
    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1

    def register(registry: PluginRegistry, *, app=None, settings=None):
        registry.data["notifiers"] = {"replacement": object()}
        raise RuntimeError("register rebound existing bucket")

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._rebind_bucket_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    original_root = reg.data
    existing_value = object()
    existing_bucket = {"existing": existing_value}
    reg.data["notifiers"] = existing_bucket

    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": False, "PLUGINS": "tests._rebind_bucket_plugin_mod"})(),
        registry=reg,
        app=None,
    )

    assert loaded == []
    assert reg.data is original_root
    assert reg.data["notifiers"] is existing_bucket
    assert reg.data["notifiers"]["existing"] is existing_value
    assert "replacement" not in reg.data["notifiers"]


def test_plugin_register_failure_restores_registry_data_root_identity_after_rebind(monkeypatch):
    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1

    def register(registry: PluginRegistry, *, app=None, settings=None):
        registry.data = {"replacement": object()}
        raise RuntimeError("register rebound registry data root")

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._rebind_root_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    original_root = reg.data
    existing_bucket = {"existing": object()}
    reg.data["notifiers"] = existing_bucket

    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": False, "PLUGINS": "tests._rebind_root_plugin_mod"})(),
        registry=reg,
        app=None,
    )

    assert loaded == []
    assert reg.data is original_root
    assert reg.data["notifiers"] is existing_bucket
    assert "replacement" not in reg.data


def test_optional_plugin_register_marks_hook_specs_optional(monkeypatch):
    mod = types.SimpleNamespace()
    mod.PLUGIN_API_VERSION = 1

    def register(registry: PluginRegistry, *, app=None, settings=None):
        @registry.on_startup
        async def startup_hook(*, app=None, settings=None):
            return None

        @registry.on_shutdown
        async def shutdown_hook(*, app=None, settings=None):
            return None

    mod.register = register

    import importlib

    def fake_import(name):
        assert name == "tests._optional_plugin_mod"
        return mod

    monkeypatch.setattr(importlib, "import_module", fake_import)

    reg = PluginRegistry()
    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": False, "PLUGINS": "tests._optional_plugin_mod"})(),
        registry=reg,
        app=None,
    )

    assert loaded == ["tests._optional_plugin_mod"]
    assert len(reg.startup_hooks) == 1
    assert reg.startup_hooks[0].optional is True
    assert reg.startup_hooks[0].module == "tests._optional_plugin_mod"
    assert len(reg.shutdown_hooks) == 1
    assert reg.shutdown_hooks[0].optional is True
    assert reg.shutdown_hooks[0].module == "tests._optional_plugin_mod"


@pytest.mark.asyncio
async def test_required_plugin_startup_hook_failure_raises() -> None:
    registry = PluginRegistry()

    @registry.on_startup
    async def required_startup_hook(*, app=None, settings=None):
        raise RuntimeError("required startup exploded")

    with pytest.raises(RuntimeError, match="required startup exploded"):
        await registry.run_startup(app=FastAPI(), settings=object())


@pytest.mark.asyncio
async def test_optional_plugin_startup_hook_failure_degrades() -> None:
    registry = PluginRegistry()
    called = {"optional": False}

    @registry.on_startup(optional=True)
    async def optional_startup_hook(*, app=None, settings=None):
        called["optional"] = True
        raise RuntimeError("optional startup exploded")

    await registry.run_startup(app=FastAPI(), settings=object())

    assert called["optional"] is True


@pytest.mark.asyncio
async def test_required_plugin_shutdown_hook_failure_raises() -> None:
    registry = PluginRegistry()

    @registry.on_shutdown
    async def required_shutdown_hook(*, app=None, settings=None):
        raise RuntimeError("required shutdown exploded")

    with pytest.raises(RuntimeError, match="required shutdown exploded"):
        await registry.run_shutdown(app=FastAPI(), settings=object())


@pytest.mark.asyncio
async def test_optional_plugin_shutdown_hook_failure_degrades() -> None:
    registry = PluginRegistry()
    called = {"optional": False}

    @registry.on_shutdown(optional=True)
    async def optional_shutdown_hook(*, app=None, settings=None):
        called["optional"] = True
        raise RuntimeError("optional shutdown exploded")

    await registry.run_shutdown(app=FastAPI(), settings=object())

    assert called["optional"] is True


@pytest.mark.asyncio
async def test_plugin_hook_with_var_keyword_receives_runtime_kwargs() -> None:
    registry = PluginRegistry()
    seen: dict[str, object] = {}

    @registry.on_startup
    async def startup_hook(**kwargs):
        seen.update(kwargs)

    app = FastAPI()
    settings = object()

    await registry.run_startup(app=app, settings=settings)

    assert seen["app"] is app
    assert seen["settings"] is settings


def test_plugin_loader_treats_false_string_config_strict_as_non_strict(monkeypatch):
    import importlib

    def fake_import(name):
        assert name == "tests._missing_optional_plugin"
        raise ImportError("missing optional plugin")

    monkeypatch.setattr(importlib, "import_module", fake_import)

    loaded = load_plugins(
        type("_Settings", (), {"CONFIG_STRICT": "false", "PLUGINS": "tests._missing_optional_plugin"})(),
        registry=PluginRegistry(),
        app=None,
    )

    assert loaded == []
