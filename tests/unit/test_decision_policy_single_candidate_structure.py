from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from application.usecases.share_resolver import decision_policy

ROOT = Path(__file__).resolve().parents[2]
DECISION_POLICY_PATH = ROOT / "application/usecases/share_resolver/decision_policy.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = DECISION_POLICY_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


@pytest.mark.asyncio
async def test_single_candidate_auto_upgrade_keeps_existing_success_path() -> None:
    picked = {"tmdb_id": 42, "media_type": "movie", "score": 0.2, "coverage": 0.1}
    cands_all = [dict(picked)]

    async def _detail_fetcher(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune Messiah",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    result = await decision_policy._single_candidate_auto_upgrade(
        picked=picked,
        cands_all=cands_all,
        q_title="Dune Messiah",
        used_title="Dune Messiah",
        q_year=2024,
        force_mt="movie",
        has_main_hint=True,
        current_score=0.2,
        current_cov=0.1,
        current_gap=0.0,
        tmdb_matcher_factory=lambda: SimpleNamespace(score_candidate_meta=lambda *_args, **_kwargs: (0.95, 0.91, None)),
        tmdb_detail_fetcher=_detail_fetcher,
    )

    assert result.upgraded is True
    assert result.detail_fetched is True
    assert picked["score"] == 0.95
    assert picked["coverage"] == 0.91
    assert picked["gap"] == decision_policy.DECIDE_SINGLE_UPGRADE_GAP
    assert cands_all[0]["_single_candidate_auto_strong"] is True


@pytest.mark.asyncio
async def test_single_candidate_auto_upgrade_treats_invalid_detail_rating_vote_count_as_zero() -> None:
    picked = {"tmdb_id": 42, "media_type": "movie", "score": 0.2, "coverage": 0.1}
    cands_all = [dict(picked)]
    seen: dict[str, object] = {}

    async def _detail_fetcher(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune Messiah",
            "year": 2024,
            "rating": "bad-rating",
            "vote_count": "bad-votes",
        }

    def _score_candidate_meta(_query_title, _query_year, candidate):  # type: ignore[no-untyped-def]
        seen["rating"] = candidate.rating
        seen["vote_count"] = candidate.vote_count
        return 0.95, 0.91, None

    result = await decision_policy._single_candidate_auto_upgrade(
        picked=picked,
        cands_all=cands_all,
        q_title="Dune Messiah",
        used_title="Dune Messiah",
        q_year=2024,
        force_mt="movie",
        has_main_hint=True,
        current_score=0.2,
        current_cov=0.1,
        current_gap=0.0,
        tmdb_matcher_factory=lambda: SimpleNamespace(score_candidate_meta=_score_candidate_meta),
        tmdb_detail_fetcher=_detail_fetcher,
    )

    assert seen == {"rating": 0.0, "vote_count": 0}
    assert result.upgraded is True
    assert result.detail_fetched is True
    assert picked["score"] == 0.95
    assert picked["coverage"] == 0.91


def test_single_candidate_auto_upgrade_is_split_into_named_helpers() -> None:
    source = DECISION_POLICY_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_single_candidate_auto_upgrade")

    assert "def _single_candidate_query_text(" in source
    assert "def _picked_candidate_identity(" in source
    assert "def _single_candidate_from_detail(" in source
    assert "def _update_single_candidate_scores(" in source
    assert "def _single_candidate_thresholds(" in source
    assert "def _mark_single_candidate_upgrade(" in source
    assert "_picked_candidate_identity(" in func_source
    assert "_single_candidate_from_detail(" in func_source
    assert "_update_single_candidate_scores(" in func_source
    assert "_mark_single_candidate_upgrade(" in func_source
    assert "CandidateShim(" not in func_source
    assert line_count <= 80, f"_single_candidate_auto_upgrade 现在还有 {line_count} 行，拆分还没到位"
