from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from domain.models import EmbyItem, LocalMeta
from notifier.metadata import tmdb_client


@pytest.mark.asyncio
async def test_fetch_tmdb_for_parses_string_false_tv_year_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    tmdb_client._tmdb_cache = None

    monkeypatch.setattr(
        tmdb_client,
        "get_settings",
        lambda: SimpleNamespace(
            TMDB_LANGUAGE="",
            TMDB_REGION="",
            TMDB_CACHE_TTL=3600,
            TMDB_CACHE_MAX_SIZE=512,
            TMDB_BACKDROP_FROM_IMAGES_ENABLED=False,
            TMDB_TV_YEAR_FALLBACK="false",
        ),
    )

    async def _fake_search(media_type: str, *, query: str, year: int | None = None, tv_year_fallback: bool = True):
        captured["tv_year_fallback"] = tv_year_fallback
        return {"results": []}

    monkeypatch.setattr(tmdb_client, "_tmdb_search", _fake_search)

    item = EmbyItem(Id="emby-1", Name="Episode 1", Type="Episode", ProductionYear=2020)
    local = LocalMeta(title="Episode 1", series_name="Show", year=2020)

    assert await tmdb_client.fetch_tmdb_for(item, local) is None
    assert captured["tv_year_fallback"] is False


def test_pick_best_tmdb_candidate_tolerates_dirty_numeric_fields() -> None:
    picked = tmdb_client._pick_best_tmdb_candidate(
        [
            {"id": 1, "vote_count": "many", "popularity": "hot"},
            {"id": 2, "vote_count": 1, "popularity": 0.5},
        ],
        None,
    )

    assert picked is not None
    assert picked["id"] == 2
