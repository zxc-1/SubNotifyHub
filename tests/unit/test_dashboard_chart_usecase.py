from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ports.settings_provider import set_settings_provider
from services.dashboard.usecases import get_dashboard_usecase


class _ConfiguredSettings:
    EMBY_BASE_URL = "https://emby.example"
    EMBY_API_KEY = "demo-key"
    TG_BOT_TOKEN = ""
    CLOUD115_COOKIE = ""
    MEDIAHELP_BASE = ""
    MEDIAHELP_BASE_URL = ""
    TG_BOT_MODE = "polling"


class _UnconfiguredSettings:
    EMBY_BASE_URL = ""
    EMBY_API_KEY = ""
    TG_BOT_TOKEN = ""
    CLOUD115_COOKIE = ""
    MEDIAHELP_BASE = ""
    MEDIAHELP_BASE_URL = ""
    TG_BOT_MODE = "polling"


def _logger():
    return SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )


def test_dashboard_chart_keeps_partial_when_emby_fallback_runs(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _fail_recent(_cfg, *, days: int):
        del days
        raise RuntimeError("emby chart failed")

    async def _snapshot():
        return [SimpleNamespace(added_at=datetime.now(timezone.utc) - timedelta(days=1))]

    monkeypatch.setattr(uc._emby, "recent_items", _fail_recent)

    app = SimpleNamespace(state=SimpleNamespace(recent_store=SimpleNamespace(snapshot=_snapshot)))
    result = asyncio.run(uc.get_chart(app=app, time_range="week", trace_id="chart-1"))

    assert result["partial"] is True
    assert "emby.chart" in result["degraded_components"]
    assert result["payload"]["total"] == 1


def test_dashboard_chart_counts_recent_store_iso_z_timestamps(monkeypatch) -> None:
    set_settings_provider(lambda: _UnconfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())
    added_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat().replace("+00:00", "Z")

    async def _snapshot():
        return [SimpleNamespace(added_at=added_at)]

    app = SimpleNamespace(state=SimpleNamespace(recent_store=SimpleNamespace(snapshot=_snapshot)))
    result = asyncio.run(uc.get_chart(app=app, time_range="week", trace_id="chart-iso-z"))

    assert result["partial"] is False
    assert result["payload"]["total"] == 1


def test_dashboard_chart_marks_store_fallback_as_degraded(monkeypatch) -> None:
    set_settings_provider(lambda: _UnconfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _snapshot():
        raise RuntimeError("store chart failed")

    app = SimpleNamespace(state=SimpleNamespace(recent_store=SimpleNamespace(snapshot=_snapshot)))
    result = asyncio.run(uc.get_chart(app=app, time_range="week", trace_id="chart-2"))

    assert result["partial"] is True
    assert "recent_store.chart" in result["degraded_components"]
    assert result["payload"]["total"] == 0
