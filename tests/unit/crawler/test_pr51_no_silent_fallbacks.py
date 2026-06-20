from __future__ import annotations

import json
import types
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

import bootstrap.bootstrap_app_factory as app_factory_module
import bootstrap.bootstrap_wiring as bootstrap_wiring
import core.plugins.loader as plugin_loader_module
from core.admin_auth import verify_password
from core.bootstrap import create_app
from core.exceptions.base import ConfigurationError
from settings.runtime import get_settings, reload_settings, set_settings

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _reset_settings_singleton_after_test():
    """重置全局 settings 单例。本文件多个插件测试会设置 fake PLUGINS 并 reload，
    若不在 teardown 复位，会泄漏到后续文件（如 ws 集成测试）导致 import 假插件失败。"""
    yield
    set_settings(None)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text("utf-8")


def test_pr51_removed_silent_fallback_patterns() -> None:
    service = _read("crawler/service.py")
    runtime = _read("crawler/runtime.py")
    sehuatang = _read("crawler/plugins/sehuatang.py")
    page_signals = _read("crawler/utils/page_signals.py")

    banned_snippets = [
        (service, 'except Exception:\n                return ""'),
        (service, "except Exception:\n                    cfg = None"),
        (runtime, "except Exception:\n                        delay = 30"),
        (page_signals, "except Exception:\n        return None"),
        (sehuatang, "except Exception:\n                    continue"),
    ]

    offenders: list[str] = []
    for src, snippet in banned_snippets:
        if snippet in src:
            offenders.append(snippet)

    assert not offenders, "发现仍未清理的静默降级/吞没片段:\n" + "\n---\n".join(offenders)


def test_admin_credentials_default_to_admin_with_forced_change(monkeypatch, tmp_path) -> None:
    # 产品策略：未配置 ADMIN_INITIAL_PASSWORD 时默认初始口令为 admin（便于开箱登录），
    # 并以 must_change_password=True 强制首次改密作为安全兜底。
    monkeypatch.delenv("ADMIN_INITIAL_PASSWORD", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.json"))
    monkeypatch.setenv("ADMIN_INIT_PASSWORD_PATH", str(tmp_path / ".admin_init_password"))
    set_settings(None)
    reload_settings()

    app = FastAPI()
    settings = get_settings()

    bootstrap_wiring.init_admin_credentials_or_raise(app=app, settings=settings)

    admin_record = json.loads((tmp_path / "admin_password.json").read_text(encoding="utf-8"))
    bootstrap_password = (tmp_path / ".admin_init_password").read_text(encoding="utf-8").strip()

    assert bootstrap_password == "admin"
    assert admin_record["must_change_password"] is True
    assert verify_password(bootstrap_password, admin_record["password_hash"]) is True


def test_admin_credentials_primary_write_failure_fails_fast(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "local-dev-secret")
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.json"))
    monkeypatch.setenv("ADMIN_INIT_PASSWORD_PATH", str(tmp_path / ".admin_init_password"))
    set_settings(None)
    reload_settings()

    real_save = bootstrap_wiring.save_admin_credentials
    call_count = {"value": 0}

    def flaky_save(*args, **kwargs):
        call_count["value"] += 1
        if call_count["value"] == 1:
            raise OSError("primary store unavailable")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(bootstrap_wiring, "save_admin_credentials", flaky_save)

    app = FastAPI()
    settings = get_settings()

    with pytest.raises(ConfigurationError, match="admin credentials not initialized"):
        bootstrap_wiring.init_admin_credentials_or_raise(app=app, settings=settings)

    assert app.state.admin_credentials_ready is False
    assert call_count["value"] == 1
    assert not (tmp_path / "admin_password.json").exists()


def test_plugin_loader_failure_only_degrades_when_optional(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("plugin loader exploded")

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_required_plugin")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(app_factory_module, "load_plugins", boom)
    set_settings(None)
    reload_settings()

    with pytest.raises(ConfigurationError):
        create_app()

    monkeypatch.setenv("OPTIONAL_PLUGINS", "tests.fake_required_plugin")
    set_settings(None)
    reload_settings()

    app = create_app()

    assert app.state.loaded_plugins == []


def test_required_plugin_failure_still_fails_fast_when_global_config_not_strict(monkeypatch) -> None:
    calls: list[tuple[tuple[str, ...], bool]] = []

    def fake_load_plugins(settings, *, registry, app):
        modules = tuple(app_factory_module._parse_plugin_module_names(getattr(settings, "PLUGINS", "")))
        strict = bool(getattr(settings, "CONFIG_STRICT", False))
        calls.append((modules, strict))
        raise RuntimeError("required plugin exploded")

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("CONFIG_STRICT", "0")
    monkeypatch.setenv("PLUGINS", "tests.fake_required_plugin")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(app_factory_module, "load_plugins", fake_load_plugins)
    set_settings(None)
    reload_settings()

    with pytest.raises(ConfigurationError):
        create_app()

    assert calls == [(("tests.fake_required_plugin",), True)]


def test_required_plugin_router_include_failure_fails_fast(monkeypatch) -> None:
    def fake_load_plugins(settings, *, registry, app):
        registry.routers.append(
            type(
                "_Spec",
                (),
                {
                    "router": APIRouter(prefix="/required-plugin"),
                    "kwargs": {},
                    "api_only": False,
                    "optional": False,
                },
            )()
        )
        return []

    real_include_router = FastAPI.include_router

    def fake_include_router(self, router, *args, **kwargs):
        if getattr(router, "prefix", "") == "/required-plugin":
            raise RuntimeError("required router exploded")
        return real_include_router(self, router, *args, **kwargs)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(app_factory_module, "load_plugins", fake_load_plugins)
    monkeypatch.setattr(FastAPI, "include_router", fake_include_router)
    set_settings(None)
    reload_settings()

    with pytest.raises(ConfigurationError):
        create_app()


def test_generated_initial_password_file_write_failure_fails_fast(monkeypatch, tmp_path) -> None:
    original_write_text = Path.write_text

    def flaky_write_text(self, data, *args, **kwargs):
        if self == tmp_path / ".admin_init_password":
            raise OSError("cannot persist generated password")
        return original_write_text(self, data, *args, **kwargs)

    monkeypatch.delenv("ADMIN_INITIAL_PASSWORD", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.json"))
    monkeypatch.setenv("ADMIN_INIT_PASSWORD_PATH", str(tmp_path / ".admin_init_password"))
    monkeypatch.setattr(Path, "write_text", flaky_write_text)
    set_settings(None)
    reload_settings()

    app = FastAPI()
    settings = get_settings()

    with pytest.raises(ConfigurationError, match="admin credentials not initialized"):
        bootstrap_wiring.init_admin_credentials_or_raise(app=app, settings=settings)

    assert app.state.admin_credentials_ready is False
    assert not (tmp_path / "admin_password.json").exists()


def test_generated_initial_password_defaults_next_to_admin_password_file(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("ADMIN_INITIAL_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_INIT_PASSWORD_PATH", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.json"))
    set_settings(None)
    reload_settings()

    app = FastAPI()
    settings = get_settings()

    bootstrap_wiring.init_admin_credentials_or_raise(app=app, settings=settings)

    derived_password_file = tmp_path / ".admin_init_password"
    assert derived_password_file.exists()
    assert derived_password_file.read_text(encoding="utf-8").strip()


def test_init_admin_credentials_fails_fast_when_existing_admin_record_is_corrupt(monkeypatch, tmp_path) -> None:
    admin_file = tmp_path / "admin_password.json"
    admin_file.write_text("{not valid json", encoding="utf-8")
    monkeypatch.delenv("ADMIN_INITIAL_PASSWORD", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(admin_file))
    monkeypatch.setenv("ADMIN_INIT_PASSWORD_PATH", str(tmp_path / ".admin_init_password"))
    set_settings(None)
    reload_settings()

    app = FastAPI()
    settings = get_settings()

    with pytest.raises(ConfigurationError, match="admin credentials not initialized"):
        bootstrap_wiring.init_admin_credentials_or_raise(app=app, settings=settings)

    assert app.state.admin_credentials_ready is False
    assert admin_file.read_text(encoding="utf-8") == "{not valid json"
    assert not (tmp_path / ".admin_init_password").exists()


def test_optional_plugin_router_include_failure_stays_degrade_with_log(monkeypatch) -> None:
    plugin_module = types.SimpleNamespace()
    plugin_module.PLUGIN_API_VERSION = 1

    def register(registry, *, app=None, settings=None):
        registry.add_router(APIRouter(prefix="/optional-plugin"), api_only=False)

    plugin_module.register = register

    original_import_module = plugin_loader_module.importlib.import_module
    original_include_router = FastAPI.include_router

    def fake_import_module(name):
        if name == "tests.fake_optional_router_plugin":
            return plugin_module
        return original_import_module(name)

    def fake_include_router(self, router, *args, **kwargs):
        if getattr(router, "prefix", "") == "/optional-plugin":
            raise RuntimeError("optional router exploded")
        return original_include_router(self, router, *args, **kwargs)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_optional_router_plugin")
    monkeypatch.setenv("OPTIONAL_PLUGINS", "tests.fake_optional_router_plugin")
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    monkeypatch.setattr(FastAPI, "include_router", fake_include_router)
    set_settings(None)
    reload_settings()

    app = create_app()

    assert app.state.loaded_plugins == ["tests.fake_optional_router_plugin"]


def test_optional_plugin_partial_registration_rolls_back_registry(monkeypatch) -> None:
    plugin_module = types.SimpleNamespace()
    plugin_module.PLUGIN_API_VERSION = 1

    def register(registry, *, app=None, settings=None):
        registry.add_router(APIRouter(prefix="/partial-optional"), api_only=False)
        raise RuntimeError("register aborted after partial mutation")

    plugin_module.register = register

    original_import_module = plugin_loader_module.importlib.import_module

    def fake_import_module(name):
        if name == "tests.fake_partial_optional_plugin":
            return plugin_module
        return original_import_module(name)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_partial_optional_plugin")
    monkeypatch.setenv("OPTIONAL_PLUGINS", "tests.fake_partial_optional_plugin")
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    set_settings(None)
    reload_settings()

    app = create_app()

    assert app.state.loaded_plugins == []
    assert all(getattr(spec.router, "prefix", "") != "/partial-optional" for spec in app.state.plugin_registry.routers)


def test_required_plugin_startup_hook_failure_fails_fast(monkeypatch) -> None:
    plugin_module = types.SimpleNamespace()
    plugin_module.PLUGIN_API_VERSION = 1

    def register(registry, *, app=None, settings=None):
        @registry.on_startup
        async def required_startup_hook(*, app=None, settings=None):
            raise RuntimeError("required startup exploded")

    plugin_module.register = register

    original_import_module = plugin_loader_module.importlib.import_module

    def fake_import_module(name, package=None):
        if name == "tests.fake_required_startup_plugin":
            return plugin_module
        return original_import_module(name, package)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_required_startup_plugin")
    monkeypatch.delenv("OPTIONAL_PLUGINS", raising=False)
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    set_settings(None)
    reload_settings()

    app = create_app()

    with pytest.raises(RuntimeError, match="required startup exploded"):
        with TestClient(app):
            pass


def test_optional_plugin_startup_hook_failure_stays_degrade_with_log(monkeypatch) -> None:
    plugin_module = types.SimpleNamespace()
    plugin_module.PLUGIN_API_VERSION = 1

    def register(registry, *, app=None, settings=None):
        @registry.on_startup
        async def optional_startup_hook(*, app=None, settings=None):
            raise RuntimeError("optional startup exploded")

    plugin_module.register = register

    original_import_module = plugin_loader_module.importlib.import_module

    def fake_import_module(name, package=None):
        if name == "tests.fake_optional_startup_plugin":
            return plugin_module
        return original_import_module(name, package)

    monkeypatch.setenv("APP_ROLE", "worker")
    monkeypatch.setenv("PLUGINS", "tests.fake_optional_startup_plugin")
    monkeypatch.setenv("OPTIONAL_PLUGINS", "tests.fake_optional_startup_plugin")
    monkeypatch.setattr(plugin_loader_module.importlib, "import_module", fake_import_module)
    set_settings(None)
    reload_settings()

    app = create_app()

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert app.state.loaded_plugins == ["tests.fake_optional_startup_plugin"]
