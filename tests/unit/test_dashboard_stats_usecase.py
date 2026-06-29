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


def _logger():
    return SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )


def test_dashboard_stats_keeps_partial_when_emby_fallback_runs(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _fail_counts(_cfg):
        raise RuntimeError("counts failed")

    async def _fail_recent(_cfg, *, days: int):
        del days
        raise RuntimeError("recent failed")

    async def _total_count():
        return 12

    async def _snapshot():
        return [SimpleNamespace(added_at=(datetime.now().replace(microsecond=0) - timedelta(days=1)))]

    monkeypatch.setattr(uc._emby, "item_counts", _fail_counts)
    monkeypatch.setattr(uc._emby, "recent_items", _fail_recent)

    app = SimpleNamespace(state=SimpleNamespace(recent_store=SimpleNamespace(total_count=_total_count, snapshot=_snapshot)))

    result = asyncio.run(uc.get_stats(app=app, trace_id="stats-1"))

    assert result["payload"]["media_total"] == 12
    assert result["payload"]["weekly_additions"] == 1
    assert result["partial"] is True
    assert "emby.item_counts" in result["degraded_components"]
    assert "emby.recent_7d" in result["degraded_components"]


def test_dashboard_stats_counts_aware_recent_store_datetimes(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _fail_counts(_cfg):
        raise RuntimeError("counts failed")

    async def _fail_recent(_cfg, *, days: int):
        del days
        raise RuntimeError("recent failed")

    async def _total_count():
        return 1

    async def _snapshot():
        return [SimpleNamespace(added_at=datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1))]

    monkeypatch.setattr(uc._emby, "item_counts", _fail_counts)
    monkeypatch.setattr(uc._emby, "recent_items", _fail_recent)

    app = SimpleNamespace(state=SimpleNamespace(recent_store=SimpleNamespace(total_count=_total_count, snapshot=_snapshot)))

    result = asyncio.run(uc.get_stats(app=app, trace_id="stats-aware"))

    assert result["payload"]["media_total"] == 1
    assert result["payload"]["weekly_additions"] == 1


def test_dashboard_stats_includes_weekly_breakdown_from_emby(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _item_counts(_cfg):
        return {"MovieCount": 10, "SeriesCount": 4}

    async def _recent_items(_cfg, *, days: int):
        assert days == 7
        return [
            {"Type": "Movie", "DateCreated": datetime.now(timezone.utc).isoformat()},
            {"Type": "Episode", "DateCreated": datetime.now(timezone.utc).isoformat()},
            {"Type": "Series", "DateCreated": datetime.now(timezone.utc).isoformat()},
            {"Type": "Audio", "DateCreated": datetime.now(timezone.utc).isoformat()},
        ]

    monkeypatch.setattr(uc._emby, "item_counts", _item_counts)
    monkeypatch.setattr(uc._emby, "recent_items", _recent_items)

    result = asyncio.run(uc.get_stats(app=SimpleNamespace(state=SimpleNamespace()), trace_id="stats-breakdown"))

    assert result["payload"]["weekly_additions"] == 4
    assert result["payload"]["weekly_breakdown"] == {
        "movie": 1,
        "series": 2,
        "other": 1,
        "total": 4,
    }
