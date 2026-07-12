from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.pages.usecases import PagesUsecase

pytestmark = pytest.mark.asyncio


async def test_dashboard_episode_label_compacts_contiguous_runs() -> None:
    from services.pages.usecases import _format_dashboard_episode_label

    keys = [(1, episode) for episode in range(1, 18)] + [(1, 182)]

    assert _format_dashboard_episode_label(keys) == "S01E01-S01E17 / S01E182"


async def test_recent_json_uses_recent_store_api_payload_when_available() -> None:
    class Store:
        async def to_api_payload(self):
            return {"ok": True, "count": 1, "total": 1, "items": [{"display_title": "片源 A"}]}

        async def snapshot(self):
            raise AssertionError("snapshot fallback should not run when to_api_payload exists")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recent_store=Store())), state=SimpleNamespace(trace_id="trace-1"))

    result = await PagesUsecase().get_recent_json(request=request, limit=10)

    assert result == {"ok": True, "count": 1, "total": 1, "items": [{"display_title": "片源 A"}]}


async def test_recent_json_api_payload_still_honors_limit() -> None:
    class Store:
        async def to_api_payload(self):
            return {
                "ok": True,
                "count": 3,
                "total": 3,
                "items": [
                    {"display_title": "片源 A"},
                    {"display_title": "片源 B"},
                    {"display_title": "片源 C"},
                ],
            }

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recent_store=Store())), state=SimpleNamespace(trace_id="trace-1"))

    result = await PagesUsecase().get_recent_json(request=request, limit=2)

    assert result["items"] == [{"display_title": "片源 A"}, {"display_title": "片源 B"}]
    assert result["count"] == 2
    assert result["total"] == 3


async def test_recent_json_emby_posters_are_cached_for_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.pages.usecases as usecases

    class Settings:
        EMBY_BASE_URL = "http://emby:8096"
        EMBY_API_KEY = "secret-token"

    class FakeEmbyClient:
        def __init__(self, *, logger):
            self.logger = logger

        async def recent_items(self, _cfg, *, days: int, limit: int):
            assert days == 3650
            assert limit == 50
            return [
                {
                    "Id": "item-1",
                    "Name": "最近电影",
                    "Type": "Movie",
                    "DateCreated": "2026-06-26T10:00:00Z",
                    "ImageTags": {"Primary": "tag-1"},
                }
            ]

    class PosterCache:
        async def cache_remote_url(self, url: str) -> str:
            assert "secret-token" in url
            return "/poster_cache/item-1.jpg"

    monkeypatch.setattr(usecases, "get_settings", lambda: Settings())
    monkeypatch.setattr(usecases, "EmbyClient", FakeEmbyClient)

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(poster_cache=PosterCache(), recent_store=None)),
        state=SimpleNamespace(trace_id="trace-emby"),
    )

    result = await PagesUsecase().get_recent_json(request=request, limit=1)

    assert result["source"] == "emby"
    assert result["items"][0]["poster_url"] == "/poster_cache/item-1.jpg"
    assert result["items"][0]["web_cover_url"] == "/poster_cache/item-1.jpg"
    assert "secret-token" not in str(result["items"][0])


async def test_recent_json_collapses_same_series_episodes_into_one_card(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.pages.usecases as usecases

    class Settings:
        EMBY_BASE_URL = "http://emby:8096"
        EMBY_API_KEY = "secret-token"

    class FakeEmbyClient:
        def __init__(self, *, logger):
            self.logger = logger

        async def recent_items(self, _cfg, *, days: int, limit: int):
            assert days == 3650
            return [
                {
                    "Id": "ep-182",
                    "SeriesId": "series-2",
                    "SeriesName": "凡人修仙传",
                    "Name": "风起天南",
                    "Type": "Episode",
                    "ParentIndexNumber": 1,
                    "IndexNumber": 182,
                    "DateCreated": "2026-07-11T12:00:00Z",
                    "SeriesPrimaryImageTag": "series-tag",
                },
                {
                    "Id": "ep-181",
                    "SeriesId": "series-1",
                    "SeriesName": "凡人修仙传",
                    "Name": "墨彩环",
                    "Type": "Episode",
                    "ParentIndexNumber": 1,
                    "IndexNumber": 181,
                    "DateCreated": "2026-07-11T11:00:00Z",
                    "SeriesPrimaryImageTag": "series-tag",
                },
            ]

    class PosterCache:
        async def cache_remote_url(self, _url: str) -> str:
            return "/poster_cache/series-1.jpg"

    monkeypatch.setattr(usecases, "get_settings", lambda: Settings())
    monkeypatch.setattr(usecases, "EmbyClient", FakeEmbyClient)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(poster_cache=PosterCache(), recent_store=None)),
        state=SimpleNamespace(trace_id="trace-series"),
    )

    result = await PagesUsecase().get_recent_json(request=request, limit=12)

    assert len(result["items"]) == 1
    item = result["items"][0]
    assert item["display_title"] == "凡人修仙传"
    assert item["episode_label"] == "S01E181-S01E182"
    assert item["episode_count"] == 2
