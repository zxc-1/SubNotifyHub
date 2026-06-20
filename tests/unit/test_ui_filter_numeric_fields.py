from __future__ import annotations

from application.usecases.share_resolver.ui_filter import get_ui_candidates


def test_get_ui_candidates_treats_invalid_sort_score_as_zero() -> None:
    result = get_ui_candidates(
        [
            {"id": 1, "title": "Bad Score", "_fused_score": "not-a-score", "score": "bad", "coverage": 0.9},
            {"id": 2, "title": "Good Score", "_fused_score": 0.8, "score": 0.8, "coverage": 0.9},
        ]
    )

    assert result["candidates"][0]["id"] == 2
