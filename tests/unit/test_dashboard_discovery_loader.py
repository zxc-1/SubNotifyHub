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
    assert result["featured_pick"].poster == ""
    assert [(item.name, item.time_label) for item in result["upcoming_items"]] == [("真实更新", "今日")]


async def test_discovery_featured_pick_builds_tmdb_poster_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TMDB 行带 poster_path 时，featured_pick.poster 拼成 w500 完整 URL。"""

    async def _provider_data(*, app):
        assert app is not None
        return {
            "tmdb_trending": {
                "results": [
                    {"name": "精选剧集", "overview": "简介", "poster_path": "/abc123.jpg"},
                ]
            },
        }

    monkeypatch.setattr(loader, "_load_provider_data", _provider_data)

    result = await loader.load_dashboard_discovery_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
    )

    assert result["featured_pick"].name == "精选剧集"
    assert result["featured_pick"].desc == "简介"
    assert result["featured_pick"].poster == "https://image.tmdb.org/t/p/w500/abc123.jpg"


async def test_discovery_featured_pick_poster_empty_for_non_tmdb_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非 TMDB 源（豆瓣/IMDb/Bangumi）行无海报字段时 poster 为空，前端降级纯文字。"""

    async def _provider_data(*, app):
        assert app is not None
        return {
            "douban_trending": {"results": [{"name": "豆瓣热榜剧", "overview": "8.5"}]},
        }

    monkeypatch.setattr(loader, "_load_provider_data", _provider_data)

    result = await loader.load_dashboard_discovery_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
    )

    assert result["featured_pick"].name == "豆瓣热榜剧"
    assert result["featured_pick"].poster == ""
