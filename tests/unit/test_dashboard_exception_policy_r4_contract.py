from __future__ import annotations

import asyncio
import builtins
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import core.services.dashboard_health as dashboard_health
from ports.settings_provider import set_settings_provider
from services.dashboard.usecases import get_dashboard_usecase


class _UnconfiguredSettings:
    EMBY_BASE_URL = ""
    EMBY_API_KEY = ""
    TG_BOT_TOKEN = ""
    CLOUD115_COOKIE = ""
    MEDIAHELP_BASE = ""
    MEDIAHELP_BASE_URL = ""
    TG_BOT_MODE = "polling"


class _ConfiguredSettings(_UnconfiguredSettings):
    EMBY_BASE_URL = "https://emby.example"
    EMBY_API_KEY = "demo-key"


def _logger():
    return SimpleNamespace(
        detail=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
    )


def test_services_state_read_failure_is_visible_degradation() -> None:
    class _BrokenState:
        @property
        def dashboard_health(self):
            raise RuntimeError("dashboard state unavailable")

    set_settings_provider(lambda: _UnconfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    result = asyncio.run(uc.get_services(app=SimpleNamespace(state=_BrokenState()), refresh=False, trace_id="svc-r4"))

    assert result["payload"]["emby"]["status"] == "offline"
    assert result["partial"] is True
    assert "dashboard_health.state" in result["degraded_components"]


def test_services_settings_read_failure_returns_stable_offline_payload() -> None:
    set_settings_provider(lambda: (_ for _ in ()).throw(RuntimeError("settings unavailable")))
    uc = get_dashboard_usecase(logger=_logger())

    result = asyncio.run(uc.get_services(app=SimpleNamespace(state=SimpleNamespace()), refresh=False, trace_id="svc-settings-r4"))

    assert result["payload"]["emby"]["status"] == "offline"
    assert result["payload"]["telegram"]["status"] == "offline"
    assert result["payload"]["cloud115"]["status"] == "offline"
    assert result["payload"]["mediahelp"]["status"] == "offline"
    assert result["partial"] is True
    assert "settings" in result["degraded_components"]


def test_stats_preserves_payload_and_all_degraded_components_when_emby_and_store_fail(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())

    async def _fail_counts(_cfg):
        raise RuntimeError("counts failed")

    async def _fail_recent(_cfg, *, days: int):
        del days
        raise RuntimeError("recent failed")

    async def _fail_total_count():
        raise RuntimeError("store total failed")

    async def _fail_snapshot():
        raise RuntimeError("store snapshot failed")

    def _fail_list_subscriptions(status=None):
        del status
        raise RuntimeError("hotlist store failed")

    monkeypatch.setattr(uc._emby, "item_counts", _fail_counts)
    monkeypatch.setattr(uc._emby, "recent_items", _fail_recent)
    # hotlist 也是 get_stats 读取的数据源之一；本用例意在验证 emby+store 全失败时
    # payload 归零且各组件降级，因此必须让 hotlist 也走失败路径，否则会读到宿主机
    # 真实订阅数据导致断言随环境漂移（测试隔离缺陷）。
    monkeypatch.setattr("douban_hotlist.store.list_subscriptions", _fail_list_subscriptions)

    app = SimpleNamespace(
        state=SimpleNamespace(
            recent_store=SimpleNamespace(
                total_count=_fail_total_count,
                snapshot=_fail_snapshot,
            )
        )
    )

    result = asyncio.run(uc.get_stats(app=app, trace_id="stats-r4"))

    assert result["payload"] == {
        "media_total": 0,
        "weekly_additions": 0,
        "hotlist_count": 0,
        "active_lists": 0,
        "pending_count": 0,
    }
    assert result["partial"] is True
    assert {
        "emby.item_counts",
        "emby.recent_7d",
        "recent_store.total_count",
        "recent_store.weekly",
        "hotlist",
    }.issubset(set(result["degraded_components"]))


def test_chart_skips_bad_items_without_marking_successful_source_degraded(monkeypatch) -> None:
    set_settings_provider(lambda: _ConfiguredSettings())
    uc = get_dashboard_usecase(logger=_logger())
    valid_date = datetime.now(timezone.utc) - timedelta(days=1)

    async def _recent_items(_cfg, *, days: int):
        del days
        return [
            {"DateCreated": valid_date.isoformat()},
            {"DateCreated": object()},
            object(),
        ]

    monkeypatch.setattr(uc._emby, "recent_items", _recent_items)

    result = asyncio.run(uc.get_chart(app=SimpleNamespace(state=SimpleNamespace()), time_range="week", trace_id="chart-r4"))

    assert result["payload"]["total"] == 1
    assert result["partial"] is False
    assert result["degraded_components"] == []


def test_dashboard_health_check_cloud115_probe_failure_returns_stable_tuple(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dashboard_health, "get_settings", lambda: SimpleNamespace(CLOUD115_COOKIE="cookie"))

    def _fail_import(_name: str):
        raise RuntimeError("cloud115 import failed")

    monkeypatch.setattr(dashboard_health.importlib, "import_module", _fail_import)

    ok, err, latency_ms = asyncio.run(dashboard_health._check_cloud115())

    assert ok is False
    assert err == "RuntimeError:cloud115 import failed"
    assert isinstance(latency_ms, int)
    assert latency_ms >= 0


def test_dashboard_health_websocket_suppression_survives_suppress_import_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dashboard_health, "get_settings", lambda: _UnconfiguredSettings())
    original_import = builtins.__import__

    def _fail_suppress_import(name: str, globals=None, locals=None, fromlist=(), level: int = 0):
        if name == "core.suppress":
            raise RuntimeError("suppress import unavailable")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _fail_suppress_import)

    state = asyncio.run(dashboard_health.run_once(SimpleNamespace(state=SimpleNamespace())))

    assert state["updated_at"]
    assert set(state["services"]) == {"emby", "telegram", "cloud115", "mediahelp"}
