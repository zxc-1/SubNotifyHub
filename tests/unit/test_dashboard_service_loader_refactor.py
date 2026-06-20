import asyncio
import importlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.pages.view_models import WeeklyVM


def test_dashboard_loader_imports_emby_provider() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")

    assert "from services.pages.dashboard.providers_emby import load_emby_recent_added" in text
    assert "async def _load_emby_recent_added" not in text


def test_dashboard_loader_no_longer_owns_health_and_label_helpers() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")

    assert "def _get_service_health" not in text
    assert "def _label" not in text


def test_dashboard_loader_no_longer_owns_weekly_assembler() -> None:
    text = Path("services/pages/dashboard_service_loader.py").read_text(encoding="utf-8")

    assert "def _build_weekly_from_recent_items" not in text


@pytest.mark.asyncio
async def test_dashboard_loader_delegates_to_extracted_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = importlib.import_module("services.pages.dashboard_service_loader")

    calls: dict[str, object] = {
        "emby": 0,
        "health": [],
        "label": [],
        "weekly": 0,
    }

    async def fake_load_emby_recent_added(**kwargs):
        assert kwargs["days"] == 7
        calls["emby"] = int(calls["emby"]) + 1
        return []

    def fake_get_service_health(services, name):
        assert isinstance(services, dict)
        casted = list(calls["health"])
        casted.append(name)
        calls["health"] = casted
        return {"ok": True, "latency_ms": 12, "error": ""}

    def fake_build_service_label(**kwargs):
        casted = list(calls["label"])
        casted.append((kwargs["configured"], kwargs["ok"]))
        calls["label"] = casted
        return ("delegated-label", "delegated-detail")

    def fake_build_weekly_from_recent_items(recent_items):
        calls["weekly"] = len(recent_items)
        return WeeklyVM(movie=1, series=2, other=3, total=6)

    fake_store = types.ModuleType("douban_hotlist.store")
    fake_store.list_subscriptions = lambda: []

    monkeypatch.setattr(loader, "load_emby_recent_added", fake_load_emby_recent_added)
    monkeypatch.setattr(loader, "get_service_health", fake_get_service_health)
    monkeypatch.setattr(loader, "build_service_label", fake_build_service_label)
    monkeypatch.setattr(loader, "build_weekly_from_recent_items", fake_build_weekly_from_recent_items)
    monkeypatch.setitem(sys.modules, "douban_hotlist.store", fake_store)

    result = await loader.load_dashboard_service_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(
            EMBY_BASE_URL="http://emby.local",
            EMBY_API_KEY="token",
            TG_BOT_TOKEN="tg-token",
            CLOUD115_COOKIE="cookie",
            MEDIAHELP_BASE="http://mediahelp.local",
            MEDIAHELP_BASE_URL="",
            TG_BOT_MODE="webhook",
        ),
        runtime_mediahelp={"have_token": True},
        health={"services": {"emby": {}, "telegram": {}, "cloud115": {}, "mediahelp": {}}},
        recent_context_task=asyncio.sleep(
            0,
            result={
                "recent_items": [
                    SimpleNamespace(added_at="2025-01-01T00:00:00Z", media_type="movie"),
                ]
            },
        ),
        recent_total=9,
    )

    assert calls["emby"] == 1
    assert calls["health"] == ["emby", "telegram", "cloud115", "mediahelp"]
    assert len(list(calls["label"])) == 4
    assert calls["weekly"] == 1
    assert result["services"]["emby_label"] == "delegated-label"
    assert result["stats"]["recent_count"] == 9
    assert result["weekly"].total == 6


@pytest.mark.asyncio
async def test_dashboard_service_loader_treats_invalid_recent_total_as_zero() -> None:
    loader = importlib.import_module("services.pages.dashboard_service_loader")

    result = await loader.load_dashboard_service_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(
            EMBY_BASE_URL="",
            EMBY_API_KEY="",
            TG_BOT_TOKEN="",
            CLOUD115_COOKIE="",
            MEDIAHELP_BASE="",
            MEDIAHELP_BASE_URL="",
            TG_BOT_MODE="polling",
        ),
        runtime_mediahelp={},
        health={},
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
        recent_total="bad",
    )

    assert result["stats"]["recent_count"] == 0


@pytest.mark.asyncio
async def test_dashboard_service_loader_treats_invalid_health_latency_as_zero() -> None:
    loader = importlib.import_module("services.pages.dashboard_service_loader")

    result = await loader.load_dashboard_service_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=SimpleNamespace(
            EMBY_BASE_URL="http://emby.local",
            EMBY_API_KEY="token",
            TG_BOT_TOKEN="",
            CLOUD115_COOKIE="",
            MEDIAHELP_BASE="",
            MEDIAHELP_BASE_URL="",
            TG_BOT_MODE="polling",
        ),
        runtime_mediahelp={},
        health={"services": {"emby": {"ok": True, "latency_ms": "bad", "error": ""}}},
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
        recent_total=1,
    )

    assert result["services"]["emby_label"] == "OK"
