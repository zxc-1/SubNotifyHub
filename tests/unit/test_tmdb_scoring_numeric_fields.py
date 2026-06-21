from __future__ import annotations

from pathlib import Path

from domain.tmdb_match.scoring import score_candidate_meta
from domain.tmdb_match.types import Candidate

ROOT = Path(__file__).resolve().parents[2]
SCORING_SOURCE = ROOT / "domain/tmdb_match/scoring.py"


def test_score_candidate_meta_treats_invalid_candidate_year_as_missing() -> None:
    cand = Candidate(
        tmdb_id=1,
        media_type="movie",
        title="Dune",
        year="not-a-year",  # type: ignore[arg-type]
        extra={},
    )

    score, coverage, matched_name = score_candidate_meta("Dune", 2024, cand)

    assert 0.0 <= score <= 1.0
    assert coverage == 1.0
    assert matched_name == "Dune"
    assert cand.extra == {"_match": {"coverage": 1.0, "matched_name": "Dune"}}


def test_score_candidate_meta_is_thin_orchestrator_with_named_helpers() -> None:
    source = SCORING_SOURCE.read_text(encoding="utf-8")

    assert "def _candidate_names(" in source
    assert "def _best_title_match(" in source
    assert "def _apply_year_proximity(" in source
    assert "def _soft_saturate_perfect_match(" in source
    assert "def _store_match_metadata(" in source

    body = source.split("def score_candidate_meta", 1)[1].split("\ndef score_candidate", 1)[0]
    assert "math.log1p(" not in body
    assert 'extra.get("popularity")' not in body
