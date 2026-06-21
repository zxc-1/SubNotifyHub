from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver import pre_resolve_cache


@pytest.mark.asyncio
async def test_fetch_title_cache_candidate_treats_bad_detail_numeric_fields_as_zero() -> None:
    class _Matcher:
        async def fetch_tmdb_detail(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return {
                "title": "Demo",
                "media_type": "movie",
                "year": 2024,
                "rating": "not-a-rating",
                "vote_count": "not-a-count",
            }

    candidate = await pre_resolve_cache._fetch_title_cache_candidate(
        cached_fp_tid=123,
        cached_fp_map={"media_type": "movie"},
        prefer_mt="movie",
        tmdb_matcher=_Matcher(),
    )

    assert candidate is not None
    assert candidate["tmdb_id"] == 123
    assert candidate["rating"] == 0.0
    assert candidate["vote_count"] == 0


@pytest.mark.asyncio
async def test_fetch_series_cache_candidate_treats_bad_detail_numeric_fields_as_zero() -> None:
    class _Matcher:
        async def fetch_tmdb_detail(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return {
                "title": "Demo Series",
                "media_type": "tv",
                "year": 2024,
                "rating": "not-a-rating",
                "vote_count": "not-a-count",
            }

    mid, candidate = await pre_resolve_cache._fetch_series_cache_candidate(
        {"tmdb_id": 456},
        tmdb_matcher=_Matcher(),
    )

    assert mid == 456
    assert candidate is not None
    assert candidate["tmdb_id"] == 456
    assert candidate["rating"] == 0.0
    assert candidate["vote_count"] == 0
