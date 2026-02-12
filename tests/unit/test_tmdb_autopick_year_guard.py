from domain.tmdb_match.autopick import should_auto_pick
from domain.tmdb_match.types import Candidate


def _cand(tid: int, title: str, year=None, cov: float = 0.8):
    return Candidate(
        tmdb_id=tid,
        media_type="tv",
        title=title,
        year=year,
        extra={"_match": {"coverage": cov}},
    )


def test_autopick_blocks_when_query_year_present_but_candidate_year_missing():
    c0 = _cand(1, "Some Show", year=None, cov=0.80)
    c1 = _cand(2, "Other", year=2023, cov=0.30)
    scores = [(c0, 0.90), (c1, 0.85)]
    assert should_auto_pick(scores, ctx={"query_year": 2023, "selected_hints_count": 1, "has_main_hint": True}) is False


def test_autopick_blocks_when_title_implies_mismatched_year():
    c0 = _cand(1, "The Great Ruler (2026)", year=None, cov=0.90)
    c1 = _cand(2, "Other", year=2023, cov=0.20)
    scores = [(c0, 0.89), (c1, 0.70)]
    assert should_auto_pick(scores, ctx={"query_year": 2023, "selected_hints_count": 1, "has_main_hint": True}) is False


def test_autopick_allows_super_high_confidence_even_if_year_missing():
    c0 = _cand(1, "Some Show", year=None, cov=0.90)
    c1 = _cand(2, "Other", year=2023, cov=0.20)
    scores = [(c0, 0.96), (c1, 0.70)]
    assert should_auto_pick(scores, ctx={"query_year": 2023, "selected_hints_count": 1, "has_main_hint": True}) is True
