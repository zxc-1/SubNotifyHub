from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver.episode_scoring import enrich_episode_scores


@pytest.mark.asyncio
async def test_enrich_episode_scores_skips_bad_tmdb_id_and_enriches_valid_candidate() -> None:
    calls: list[tuple[int, int]] = []

    async def fetch_season_total(tmdb_id: int, season_no: int) -> int:
        calls.append((tmdb_id, season_no))
        return 4

    candidates: list[dict[str, Any]] = [
        {
            "tmdb_id": "bad-id",
            "media_type": "tv",
            "title": "Broken candidate",
            "score": 0.9,
        },
        {
            "tmdb_id": "20",
            "media_type": "tv",
            "title": "Episode matched show",
            "score": 0.2,
            "year": 2024,
        },
    ]

    enriched = await enrich_episode_scores(
        candidates=candidates,
        episode_set=[1, 2, 3, 4],
        season_hint=1,
        query_year=2024,
        fetch_season_total=fetch_season_total,
    )

    assert enriched is candidates
    assert calls == [(20, 1)]
    assert "_episode_score" not in candidates[0]
    assert candidates[1]["_episode_score"] == 1.0
    assert candidates[1]["_fused_score"] > 0.0


@pytest.mark.asyncio
async def test_enrich_episode_scores_skips_bool_tmdb_id() -> None:
    calls: list[tuple[int, int]] = []

    async def fetch_season_total(tmdb_id: int, season_no: int) -> int:
        calls.append((tmdb_id, season_no))
        return 4

    candidates: list[dict[str, Any]] = [
        {
            "tmdb_id": True,
            "media_type": "tv",
            "title": "Boolean id candidate",
            "score": 0.9,
        }
    ]

    enriched = await enrich_episode_scores(
        candidates=candidates,
        episode_set=[1, 2, 3, 4],
        season_hint=1,
        query_year=2024,
        fetch_season_total=fetch_season_total,
    )

    assert enriched is candidates
    assert calls == []
    assert "_episode_score" not in candidates[0]
