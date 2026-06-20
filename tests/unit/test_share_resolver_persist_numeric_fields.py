from __future__ import annotations

from typing import Any

import pytest


@pytest.mark.asyncio
async def test_persist_auto_mapping_uses_zero_confidence_for_bad_picked_score(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import persist

    captured: dict[str, Any] = {}

    def _upsert_mapping(**kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(persist, "upsert_mapping", _upsert_mapping)

    await persist._persist_auto_mapping(
        share_code="abc",
        receive_code="pw",
        file_sig="sig",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_season=None,
        picked={
            "tmdb_id": 1,
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "score": "not-a-score",
        },
        auto_strength_eff="strong",
    )

    assert captured["tmdb_id"] == 1
    assert captured["confidence"] == 0.0


@pytest.mark.asyncio
async def test_persist_auto_mapping_uses_none_season_for_bad_used_season(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import persist

    captured: dict[str, Any] = {}

    def _upsert_mapping(**kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(persist, "upsert_mapping", _upsert_mapping)

    await persist._persist_auto_mapping(
        share_code="abc",
        receive_code="pw",
        file_sig="sig",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_season="bad-season",  # type: ignore[arg-type]
        picked={
            "tmdb_id": 1,
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "score": 0.91,
        },
        auto_strength_eff="strong",
    )

    assert captured["tmdb_id"] == 1
    assert captured["season"] is None
