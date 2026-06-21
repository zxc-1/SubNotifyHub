from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver import scoring

ROOT = Path(__file__).resolve().parents[2]
SCORING_PATH = ROOT / "application/usecases/share_resolver/scoring.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = SCORING_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_should_auto_pick_from_candidates_keeps_existing_conversion(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: dict[str, object] = {}

    class _Matcher:
        def should_auto_pick(self, scored):  # type: ignore[no-untyped-def]
            seen["scored"] = scored
            return True

    monkeypatch.setattr(scoring, "tmdb", lambda: _Matcher())

    assert (
        scoring.should_auto_pick_from_candidates(
            [
                {"tmdb_id": "bad", "score": 0.99},
                {"tmdb_id": "42", "media_type": "TV", "title": "Demo", "year": "2024", "rating": "bad", "vote_count": "bad", "coverage": "bad"},
            ]
        )
        is True
    )
    scored = seen["scored"]
    assert len(scored) == 1  # type: ignore[arg-type]
    cand, score = scored[0]  # type: ignore[index]
    assert cand.tmdb_id == 42
    assert cand.media_type == "tv"
    assert cand.year == 2024
    assert cand.rating == 0.0
    assert cand.vote_count == 0
    assert score == 0.0


def test_should_auto_pick_from_candidates_is_split_into_named_helpers() -> None:
    source = SCORING_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("should_auto_pick_from_candidates")

    assert "def _candidate_tmdb_id(" in source
    assert "def _candidate_year(" in source
    assert "def _candidate_numeric(" in source
    assert "def _candidate_extra_with_match(" in source
    assert "def _candidate_score_value(" in source
    assert "def _scored_candidate_from_dict(" in source
    assert "def _scored_candidates(" in source
    assert "_scored_candidates(" in func_source
    assert "CandidateShim(" not in func_source
    assert "for d in xs:" not in func_source
    assert line_count <= 10, f"should_auto_pick_from_candidates 现在还有 {line_count} 行，拆分还没到位"
