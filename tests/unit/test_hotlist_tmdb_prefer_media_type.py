from __future__ import annotations

import pytest

from domain.tmdb_match.types import Candidate


@pytest.mark.asyncio
async def test_resolve_tmdb_by_title_hard_filters_preferred_tv(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver_tmdb_ops
    from integrations.tmdb_match import tmdb_match_api

    cache_writes: dict[str, dict[str, object]] = {}

    class Store:
        async def get_json(self, key: str):
            return None

        async def set_json(self, key: str, payload: dict[str, object], ttl_sec: int):
            cache_writes[key] = dict(payload)

    async def fake_search(query: str, *, year=None, limit: int = 12):
        assert query == "龙之家族"
        return [
            Candidate(176023, "movie", "龙之家族", 1988, vote_count=8),
            Candidate(94997, "tv", "权力的游戏前传：龙族", 2022, vote_count=2500, extra={"_aliases": ["龙之家族"]}),
        ]

    monkeypatch.setattr(resolver_tmdb_ops, "get_kv_store_async", lambda: Store())
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", fake_search)

    resolved = await resolver_tmdb_ops.resolve_tmdb_by_title("龙之家族", prefer_media_type="tv")

    assert resolved == {"tmdb_id": 94997, "media_type": "tv", "name": "龙之家族", "year": 2022}
    cache_key = resolver_tmdb_ops._build_title_tmdb_cache_key("龙之家族", year=None, prefer_media_type="tv")
    assert cache_writes[cache_key]["media_type"] == "tv"


@pytest.mark.asyncio
async def test_title_tmdb_cache_ignores_media_type_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver_tmdb_ops

    class Store:
        async def get_json(self, key: str):
            return {"tmdb_id": 176023, "media_type": "movie", "name": "龙之家族", "year": 1988}

    monkeypatch.setattr(resolver_tmdb_ops, "get_kv_store_async", lambda: Store())

    cached = await resolver_tmdb_ops._read_title_tmdb_cache(
        "hotlist:tmdb:title:龙之家族:0:tv",
        query_title="龙之家族",
        year=None,
        prefer_media_type="tv",
        detail=False,
    )

    assert cached is None
