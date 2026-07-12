from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from services.pages import dashboard_discovery_loader as loader

pytestmark = pytest.mark.asyncio


async def test_discovery_context_never_uses_recent_items_or_placeholder_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _no_provider_data(*, app):
        assert app is not None
        return {}

    monkeypatch.setattr(loader, "_load_provider_data", _no_provider_data)

    result = await loader.load_dashboard_discovery_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        recent_context_task=asyncio.sleep(
            0,
            result={"recent_items": [SimpleNamespace(display_title="最近入库不属于发现源")]},
        ),
    )

    assert result["featured_pick"].name == ""
    assert result["featured_pick"].desc == ""
    assert result["upcoming_items"] == []


async def test_discovery_context_keeps_only_real_provider_rows_without_padding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _provider_data(*, app):
        assert app is not None
        return {
            "tmdb_trending": {"results": [{"name": "真实精选"}]},
            "tmdb_airing_today": {"results": [{"name": "真实更新"}]},
        }

    monkeypatch.setattr(loader, "_load_provider_data", _provider_data)

    result = await loader.load_dashboard_discovery_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
    )

    assert result["featured_pick"].name == "真实精选"
    assert result["featured_pick"].desc == ""
    assert [(item.name, item.time_label) for item in result["upcoming_items"]] == [("真实更新", "今日")]
