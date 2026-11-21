from __future__ import annotations

from dataclasses import dataclass

import pytest


@dataclass
class Candidate:
    tmdb_id: int
    media_type: str
    title: str
    year: int | None = None
    vote_count: int = 0


@pytest.mark.asyncio
async def test_resolve_tmdb_by_title_hard_filters_preferred_tv(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver_tmdb_ops

    cache_writes: dict[str, dict[str, object]] = {}

    class Store:
        async def get_json(self, key: str):
            return None

        async def set_json(self, key: str, payload: dict[str, object], ttl_sec: int):
            cache_writes[key] = dict(payload)

    async def fake_search(query: str, *, year=None, limit: int = 12):
        assert query == "龙之家族"
        return [
            Candidate(176023, "movie", "龙之家族", 1988, 8),
            Candidate(94997, "tv", "权力的游戏前传：龙族", 2022, 2500),
        ]

    def fake_score(query: str, year, candidate: Candidate):
        if candidate.media_type == "movie":
            return 1.0, 1.0, candidate.title
        return 0.82, 0.8, candidate.title

    async def fake_import_deps():
        return fake_search, fake_score

    monkeypatch.setattr(resolver_tmdb_ops, "get_kv_store_async", lambda: Store())
    monkeypatch.setattr(resolver_tmdb_ops, "_import_tmdb_title_search_deps", fake_import_deps)

    resolved = await resolver_tmdb_ops.resolve_tmdb_by_title("龙之家族", prefer_media_type="tv")

    assert resolved == {"tmdb_id": 94997, "media_type": "tv", "name": "权力的游戏前传：龙族", "year": 2022}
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
