from __future__ import annotations

import pytest

from application.usecases.share_resolver import title_alias


@pytest.mark.asyncio
async def test_alias_boost_uses_existing_fused_score_before_raw_score(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch_title_aliases(tmdb_id: int, media_type: str, *, timeout: float = 3.0) -> list[str]:
        assert tmdb_id == 100
        assert media_type == "tv"
        return ["Alias Title"]

    monkeypatch.setattr(title_alias, "fetch_title_aliases", fake_fetch_title_aliases)
    candidates = [{"tmdb_id": 100, "media_type": "tv", "score": 0.62, "_fused_score": 0.85}]

    await title_alias.boost_candidates_with_aliases(candidates, "Alias Title")

    assert candidates[0]["score"] == 0.62
    assert candidates[0]["_fused_score"] == 0.93


def test_episode_scoring_treats_zero_fused_score_as_explicit() -> None:
    from application.usecases.share_resolver import episode_scoring

    candidate = {"score": 0.95, "_fused_score": 0.0, "year": 2020}

    total = episode_scoring._attach_episode_metrics(
        candidate,
        episode_set=[1, 2, 3],
        season_total=10,
        query_year=2020,
    )

    assert total == pytest.approx(0.253)
    assert candidate["_total_score"] == pytest.approx(0.253)

    episode_scoring._update_fused_score(candidate, total)

    assert candidate["_fused_score"] == pytest.approx(0.253)
