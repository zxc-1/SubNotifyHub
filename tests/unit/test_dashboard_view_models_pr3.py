from __future__ import annotations

import importlib
import importlib.util
from types import SimpleNamespace

import pytest

import services.pages.view_models as view_models
from services.pages.view_models import (
    FeaturedPickVM,
    PushLogItemVM,
    UpcomingItemVM,
    WatchingItemVM,
    build_dashboard_context,
)


def test_dashboard_loader_modules_exist() -> None:
    modules = [
        ("services.pages.dashboard_recent_loader", "load_dashboard_recent_context"),
        ("services.pages.dashboard_watch_loader", "load_dashboard_watch_context"),
        ("services.pages.dashboard_discovery_loader", "load_dashboard_discovery_context"),
        ("services.pages.dashboard_service_loader", "load_dashboard_service_context"),
    ]

    for module_name, func_name in modules:
        spec = importlib.util.find_spec(module_name)
        assert spec is not None, module_name
        mod = importlib.import_module(module_name)
        assert callable(getattr(mod, func_name, None)), func_name


@pytest.mark.asyncio
async def test_build_dashboard_context_merges_loader_patches(monkeypatch: pytest.MonkeyPatch) -> None:
    recent_loader = importlib.import_module("services.pages.dashboard_recent_loader")
    watch_loader = importlib.import_module("services.pages.dashboard_watch_loader")
    discovery_loader = importlib.import_module("services.pages.dashboard_discovery_loader")
    service_loader = importlib.import_module("services.pages.dashboard_service_loader")

    async def _recent(**kwargs):
        assert kwargs["recent_total"] == 8
        return {
            "poster_wall_urls": ["https://img.example/poster.jpg"],
            "push_items": [PushLogItemVM(text="入库：片源 A", ago="1 分钟前")],
            "recent_items": [SimpleNamespace(display_title="片源 A")],
        }

    async def _watch(**kwargs):
        recent_context = await kwargs["recent_context_task"]
        assert recent_context["recent_items"][0].display_title == "片源 A"
        return {
            "watching_items": [WatchingItemVM(name="追剧 A", progress=88, ep_label="S01E02")],
        }

    async def _discovery(**kwargs):
        recent_context = await kwargs["recent_context_task"]
        assert recent_context["recent_items"][0].display_title == "片源 A"
        return {
            "featured_pick": FeaturedPickVM(name="今日精选 A", desc="desc"),
            "upcoming_items": [UpcomingItemVM(name="本周更新 A", time_label="今日", is_today=True)],
        }

    async def _service(**kwargs):
        return {
            "services": {
                "telegram": True,
                "telegram_mode": "Webhook",
                "telegram_label": "Webhook",
            },
            "stats": {
                "recent_count": 8,
                "cloud_status": "已配置",
            },
        }

    async def _stats(**_kwargs):
        return {
            "stats": {
                "media_total": 123,
                "weekly_additions": 7,
                "hotlist_count": 6,
            }
        }

    monkeypatch.setattr(recent_loader, "load_dashboard_recent_context", _recent)
    monkeypatch.setattr(watch_loader, "load_dashboard_watch_context", _watch)
    monkeypatch.setattr(discovery_loader, "load_dashboard_discovery_context", _discovery)
    monkeypatch.setattr(service_loader, "load_dashboard_service_context", _service)
    monkeypatch.setattr("services.pages.view_models._load_dashboard_stats_context", _stats)

    ctx = await build_dashboard_context(
        is_authed=True,
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(),
        store=None,
        runtime_mediahelp={},
        recent_total=8,
    )

    assert ctx.poster_wall_urls == ["https://img.example/poster.jpg"]
    assert ctx.push_items[0].text == "入库：片源 A"
    assert ctx.watching_items[0].name == "追剧 A"
    assert ctx.featured_pick.name == "今日精选 A"
    assert ctx.upcoming_items[0].name == "本周更新 A"
    assert ctx.services.telegram is True
    assert ctx.services.telegram_mode == "Webhook"
    assert ctx.stats.media_total == 123
    assert ctx.stats.weekly_additions == 7
    assert ctx.stats.hotlist_count == 6
    assert ctx.stats.recent_count == 8
    assert ctx.stats.cloud_status == "已配置"


@pytest.mark.asyncio
async def test_build_dashboard_context_keeps_defaults_when_loader_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    recent_loader = importlib.import_module("services.pages.dashboard_recent_loader")
    watch_loader = importlib.import_module("services.pages.dashboard_watch_loader")
    discovery_loader = importlib.import_module("services.pages.dashboard_discovery_loader")
    service_loader = importlib.import_module("services.pages.dashboard_service_loader")

    async def _boom(**_kwargs):
        raise RuntimeError("boom")

    async def _recent(**_kwargs):
        return {"recent_items": []}

    monkeypatch.setattr(recent_loader, "load_dashboard_recent_context", _recent)
    monkeypatch.setattr(watch_loader, "load_dashboard_watch_context", _boom)
    monkeypatch.setattr(discovery_loader, "load_dashboard_discovery_context", _boom)
    monkeypatch.setattr(service_loader, "load_dashboard_service_context", _boom)
    monkeypatch.setattr("services.pages.view_models._load_dashboard_stats_context", _boom)

    ctx = await build_dashboard_context(
        is_authed=True,
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(),
        store=None,
        runtime_mediahelp={},
        recent_total=0,
    )

    assert ctx.push_items == []
    assert ctx.poster_wall_urls == []
    assert ctx.watching_items == []
    assert ctx.featured_pick.name == ""
    assert ctx.upcoming_items == []
    assert ctx.stats.recent_count == 0
    assert ctx.services.telegram is False


@pytest.mark.asyncio
async def test_dashboard_stats_context_treats_invalid_numeric_payload_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    dashboard_usecases = importlib.import_module("services.dashboard.usecases")

    class FakeDashboardUsecase:
        def __init__(self, *, logger):
            self.logger = logger

        async def get_stats(self, *, app):
            return {
                "payload": {
                    "media_total": "bad",
                    "weekly_additions": 3,
                    "hotlist_count": "bad",
                    "active_lists": 2,
                    "pending_count": None,
                }
            }

    monkeypatch.setattr(dashboard_usecases, "DashboardUsecase", FakeDashboardUsecase)

    result = await view_models._load_dashboard_stats_context(app=SimpleNamespace())

    assert result["stats"] == {
        "media_total": 0,
        "weekly_additions": 3,
        "hotlist_count": 0,
        "active_lists": 2,
        "pending_count": 0,
    }
