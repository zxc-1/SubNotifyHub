from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver import tmdb_lookup_parts


def test_normalize_seed_candidates_skips_bad_items_without_dropping_good_ones() -> None:
    seeds = tmdb_lookup_parts._normalize_seed_candidates(
        seed_candidates=[
            {"tmdb_id": "bad-id", "title": "bad"},
            {"tmdb_id": "321", "title": "good"},
            {"tmdb_id": 0, "title": "zero"},
        ]
    )

    assert seeds == [{"tmdb_id": "321", "title": "good"}]


@pytest.mark.asyncio
async def test_append_cached_fp_seed_treats_bad_detail_numeric_fields_as_zero() -> None:
    class _Matcher:
        async def fetch_tmdb_detail(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return {
                "title": "Demo",
                "media_type": "movie",
                "year": 2024,
                "rating": "not-a-rating",
                "vote_count": "not-a-count",
            }

        def score_candidate_meta(self, *_args: Any, **_kwargs: Any) -> tuple[float, float, dict[str, Any]]:
            return 0.92, 0.9, {}

    seeds = await tmdb_lookup_parts._append_cached_fp_seed_if_needed(
        cached_fp_tid=123,
        force_mt="movie",
        q_title="Demo",
        q_year=2024,
        seeds=[],
        gmap={},
        tmdb_matcher=_Matcher(),
    )

    assert len(seeds) == 1
    assert seeds[0]["tmdb_id"] == 123
    assert seeds[0]["rating"] == 0.0
    assert seeds[0]["vote_count"] == 0
    assert seeds[0]["score"] == 0.92


@pytest.mark.asyncio
async def test_apply_episode_scores_sorts_safely_when_existing_score_is_bad() -> None:
    class _Matcher:
        async def fetch_tv_season_episode_count(self, *_args: Any, **_kwargs: Any) -> int:
            return 4

    candidates = [
        {
            "tmdb_id": 10,
            "media_type": "movie",
            "title": "Bad stale score",
            "score": "not-a-score",
            "_fused_score": "not-a-fused-score",
        },
        {
            "tmdb_id": 20,
            "media_type": "tv",
            "title": "Episode matched show",
            "score": 0.2,
            "year": 2024,
        },
    ]

    sorted_candidates = await tmdb_lookup_parts._apply_episode_scores_if_needed(
        cands_all=candidates,
        episode_set=[1, 2, 3, 4],
        season_hint_eff=1,
        q_year=2024,
        tmdb_matcher=_Matcher(),
    )

    assert sorted_candidates[0]["tmdb_id"] == 20
    assert sorted_candidates[0]["_episode_score"] == 1.0
    assert sorted_candidates[0]["_fused_score"] > 0.0
