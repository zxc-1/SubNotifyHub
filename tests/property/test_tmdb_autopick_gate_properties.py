from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from domain.tmdb_match.autopick import should_auto_pick
from domain.tmdb_match.types import Candidate


def _candidate(
    tmdb_id: int,
    title: str,
    *,
    year: int | None,
    coverage: float,
    support_weight: int = 1,
    support_main: int = 1,
) -> Candidate:
    return Candidate(
        tmdb_id=tmdb_id,
        media_type="tv",
        title=title,
        year=year,
        extra={
            "_match": {"coverage": coverage},
            "_support_count": 1,
            "_support_weight": support_weight,
            "_support_main": support_main,
        },
    )


@settings(max_examples=50)
@given(
    title_has_mismatched_year=st.booleans(),
    score=st.floats(min_value=0.89, max_value=0.99, allow_nan=False, allow_infinity=False),
    coverage=st.floats(min_value=0.85, max_value=0.95, allow_nan=False, allow_infinity=False),
)
def test_named_gate_refactor_preserves_year_guard_truth_table(
    title_has_mismatched_year: bool,
    score: float,
    coverage: float,
) -> None:
    title = "Some Show (2026)" if title_has_mismatched_year else "Some Show"
    scores = [
        (_candidate(1, title, year=None, coverage=coverage), score),
        (_candidate(2, "Other Show", year=2023, coverage=0.20), 0.70),
    ]
    ctx = {
        "query_title": "Some Show",
        "query_year": 2023,
        "selected_hints_count": 1,
        "has_main_hint": True,
    }

    if title_has_mismatched_year:
        expected = not (score < 0.96 or coverage < 0.90)
    else:
        expected = not (score < 0.95 or coverage < 0.90)

    assert should_auto_pick(scores, ctx=ctx) is expected


@settings(max_examples=50)
@given(
    low_score=st.one_of(
        st.floats(min_value=0.0, max_value=0.919, allow_nan=False, allow_infinity=False),
        st.floats(min_value=0.92, max_value=0.99, allow_nan=False, allow_infinity=False),
    ),
    low_coverage=st.one_of(
        st.floats(min_value=0.0, max_value=0.799, allow_nan=False, allow_infinity=False),
        st.floats(min_value=0.80, max_value=0.95, allow_nan=False, allow_infinity=False),
    ),
)
def test_named_gate_refactor_preserves_count_mismatch_blocking(
    low_score: float,
    low_coverage: float,
) -> None:
    if low_score >= 0.92 and low_coverage >= 0.80:
        return

    scores = [
        (_candidate(1, "Long Enough Title", year=2024, coverage=low_coverage), low_score),
        (_candidate(2, "Runner Up", year=2024, coverage=0.20), 0.10),
    ]
    ctx = {
        "query_title": "Long Enough Title",
        "count_mismatch": True,
        "selected_hints_count": 2,
        "has_main_hint": True,
    }

    assert should_auto_pick(scores, ctx=ctx) is False
