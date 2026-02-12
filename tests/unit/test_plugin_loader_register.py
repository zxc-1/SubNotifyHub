from __future__ import annotations

import types

from core.plugins import load_plugins
from core.plugins import PluginRegistry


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
