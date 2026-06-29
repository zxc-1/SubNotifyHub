from __future__ import annotations

import asyncio
import sys
import types

from ports.settings_provider import set_settings_provider
from services.dashboard.usecases import get_dashboard_usecase


class _DummySettings:
    EMBY_BASE_URL = ""
    EMBY_API_KEY = ""
    TG_BOT_TOKEN = ""
    CLOUD115_COOKIE = ""
    MEDIAHELP_BASE = ""
    MEDIAHELP_BASE_URL = ""
    TG_BOT_MODE = "polling"


def test_dashboard_services_fallback_config_only_no_configured():
    # No dashboard_health cache -> config-only fallback, all unconfigured
    set_settings_provider(lambda: _DummySettings())

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = asyncio.run(uc.get_services(app=app, refresh=False, trace_id="t1"))
    payload = r["payload"]
    assert payload["emby"]["status"] == "offline"
    assert payload["telegram"]["status"] == "offline"
    assert payload["cloud115"]["status"] == "offline"
    assert payload["mediahelp"]["status"] == "offline"
    assert r["degraded_components"] == []


def test_dashboard_services_configured_without_health_snapshot_is_not_online():
    class S(_DummySettings):
        EMBY_BASE_URL = "http://emby.local"
        EMBY_API_KEY = "emby-key"
        TG_BOT_TOKEN = "tg-token"
        CLOUD115_COOKIE = "UID=demo"

    set_settings_provider(lambda: S())

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = asyncio.run(uc.get_services(app=app, refresh=False, trace_id="t-configured"))
    payload = r["payload"]

    for name in ("emby", "telegram", "cloud115"):
        assert payload[name]["configured"] is True
        assert payload[name]["ok"] is False
        assert payload[name]["status"] == "warning"
        assert payload[name]["detail"] == "待检测"
        assert name in r["degraded_components"]
    assert r["partial"] is True


def test_dashboard_services_marks_degraded_when_configured_but_not_online():
    # dashboard_health has a configured service but ok=False -> should degrade
    class S(_DummySettings):
        EMBY_BASE_URL = "http://x"
        EMBY_API_KEY = "k"

    set_settings_provider(lambda: S())

    app = types.SimpleNamespace(
        state=types.SimpleNamespace(
            dashboard_health={
                "updated_at": "now",
                "services": {
                    "emby": {"configured": True, "ok": False, "error": "timeout"},
                    "telegram": {"configured": False, "ok": False},
                    "cloud115": {"configured": False, "ok": False},
                    "mediahelp": {"configured": False, "ok": False},
                },
            }
        )
    )
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = asyncio.run(uc.get_services(app=app, refresh=False, trace_id="t2"))
    assert "emby" in (r["degraded_components"] or [])
    assert r["partial"] is True


def test_dashboard_services_refresh_does_not_emit_websocket_event(monkeypatch):
    set_settings_provider(lambda: _DummySettings())

    import core.services as core_services

    calls = []
    dashboard_health_module = types.ModuleType("core.services.dashboard_health")

    async def _run_once(_app, **kwargs):
        calls.append(kwargs)
        _app.state.dashboard_health = {
            "updated_at": "now",
            "services": {
                "emby": {"configured": False, "ok": False},
                "telegram": {"configured": False, "ok": False},
                "cloud115": {"configured": False, "ok": False},
                "mediahelp": {"configured": False, "ok": False},
            },
        }
        return _app.state.dashboard_health

    dashboard_health_module.run_once = _run_once
    monkeypatch.setitem(sys.modules, "core.services.dashboard_health", dashboard_health_module)
    monkeypatch.setattr(core_services, "dashboard_health", dashboard_health_module, raising=False)

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    result = asyncio.run(uc.get_services(app=app, refresh=True, trace_id="t-no-ws"))

    assert result["payload"]["updated_at"] == "now"
    assert calls == [{"emit_ws": False}]


def test_dashboard_services_refresh_failure_marks_partial_component(monkeypatch):
    set_settings_provider(lambda: _DummySettings())

    import core.services as core_services
    import core.services.dashboard_health  # noqa: F401

    dashboard_health_module = types.ModuleType("core.services.dashboard_health")

    async def _boom(_app):
        raise RuntimeError("refresh failed")

    dashboard_health_module.run_once = _boom
    # 包对象可能已经缓存了子模块属性，光改 sys.modules 在某些执行顺序下不生效。
    monkeypatch.setitem(sys.modules, "core.services.dashboard_health", dashboard_health_module)
    monkeypatch.setattr(core_services, "dashboard_health", dashboard_health_module, raising=False)

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = asyncio.run(uc.get_services(app=app, refresh=True, trace_id="t3"))

    assert r["partial"] is True
    assert "dashboard_health.refresh" in (r["degraded_components"] or [])


def test_dashboard_services_refresh_failure_marks_partial_component_when_submodule_preloaded(monkeypatch):
    set_settings_provider(lambda: _DummySettings())

    from core.services import dashboard_health as live_dashboard_health

    dashboard_health_module = types.ModuleType("core.services.dashboard_health")

    async def _boom(_app):
        raise RuntimeError("refresh failed")

    dashboard_health_module.run_once = _boom
    monkeypatch.setitem(sys.modules, "core.services.dashboard_health", dashboard_health_module)

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = asyncio.run(uc.get_services(app=app, refresh=True, trace_id="t4"))

    assert live_dashboard_health is not dashboard_health_module
    assert r["partial"] is True
    assert "dashboard_health.refresh" in (r["degraded_components"] or [])
