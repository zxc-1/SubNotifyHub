from __future__ import annotations

import types

import pytest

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


@pytest.mark.asyncio
async def test_dashboard_services_fallback_config_only_no_configured():
    # No dashboard_health cache -> config-only fallback, all unconfigured
    set_settings_provider(lambda: _DummySettings())

    app = types.SimpleNamespace(state=types.SimpleNamespace(dashboard_health=None))
    logger = types.SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )
    uc = get_dashboard_usecase(logger=logger)

    r = await uc.get_services(app=app, refresh=False, trace_id="t1")
    payload = r["payload"]
    assert payload["emby"]["status"] == "offline"
    assert payload["telegram"]["status"] == "offline"
    assert payload["cloud115"]["status"] == "offline"
    assert payload["mediahelp"]["status"] == "offline"
    assert r["degraded_components"] == []


@pytest.mark.asyncio
async def test_dashboard_services_marks_degraded_when_configured_but_not_online():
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

    r = await uc.get_services(app=app, refresh=False, trace_id="t2")
    assert "emby" in (r["degraded_components"] or [])
    assert r["partial"] is True
