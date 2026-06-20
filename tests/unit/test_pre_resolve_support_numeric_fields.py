from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver import pre_resolve_support


@pytest.mark.asyncio
async def test_validate_explicit_tmdb_id_treats_bad_detail_numeric_fields_as_zero() -> None:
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
            return 0.95, 0.9, {}

    seed = await pre_resolve_support._validate_explicit_tmdb_id(
        explicit_tid=123,
        explicit_is_explicit=True,
        q_title="Demo",
        q_year=2024,
        prefer_mt="movie",
        evidence_tvish=False,
        tmdb_matcher=_Matcher(),
        decision_trace=[],
    )

    assert seed is not None
    assert seed["tmdb_id"] == 123
    assert seed["rating"] == 0.0
    assert seed["vote_count"] == 0


@pytest.mark.asyncio
async def test_resolve_from_imdb_id_treats_bad_seed_vote_count_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import gateways

    class _Candidate:
        tmdb_id = 456
        media_type = "movie"
        title = "Demo"
        year = 2024
        vote_count = "also-bad"
        extra = {"title": "Demo", "vote_count": "not-a-count"}

    async def _find_by_external_id(*_args: Any, **_kwargs: Any) -> list[_Candidate]:
        return [_Candidate()]

    class _Matcher:
        def score_candidate_meta(self, *_args: Any, **_kwargs: Any) -> tuple[float, float, dict[str, Any]]:
            return 0.91, 0.88, {}

    monkeypatch.setattr(gateways, "tmdb_find_by_external_id_safe", _find_by_external_id)

    seed = await pre_resolve_support._resolve_from_imdb_id(
        imdb_id="tt1234567",
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        strong_tv_evidence=False,
        tmdb_matcher=_Matcher(),
        decision_trace=[],
    )

    assert seed is not None
    assert seed["tmdb_id"] == 456
    assert seed["vote_count"] == 0
    assert seed["score"] == 0.91
