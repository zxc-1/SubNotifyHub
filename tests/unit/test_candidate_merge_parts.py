from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver.candidate_merge_parts import (
    apply_title_cache_bias,
    build_candidate_list,
    compute_top1_consensus,
    sort_by_fused_score,
)

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_MERGE_PARTS_PATH = ROOT / "application/usecases/share_resolver/candidate_merge_parts.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = CANDIDATE_MERGE_PARTS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_candidate_sort_helpers_treat_invalid_numeric_scores_as_zero() -> None:
    candidates = [
        {"tmdb_id": 1, "score": "not-a-number"},
        {"tmdb_id": 2, "score": 0.70},
        {"tmdb_id": 3, "_fused_score": "bad", "score": 0.90},
    ]

    assert [item["tmdb_id"] for item in sort_by_fused_score(candidates)] == [3, 2, 1]

    merged = {(int(item["tmdb_id"]), "movie"): dict(item) for item in candidates}
    assert [item["tmdb_id"] for item in build_candidate_list(merged)] == [3, 2, 1]


def test_title_cache_bias_treats_invalid_scores_as_zero_for_matching_candidate() -> None:
    candidates = [{"tmdb_id": 88, "score": "not-a-score", "_fused_score": "bad-fused"}]

    apply_title_cache_bias(candidates, cached_fp_tid=88, bias=0.06)

    assert candidates[0]["score"] == 0.06
    assert candidates[0]["_fused_score"] == 0.06
    assert candidates[0]["_prior"] == "title_cache"


def test_compute_top1_consensus_keeps_existing_score_and_identity_rules() -> None:
    gmap = {
        "main": {
            "results": [
                {"id": "bad", "media_type": "movie", "score": 0.99},
                {"id": 1, "media_type": "movie", "score": "bad-score"},
                {"tmdb_id": "2", "media_type": "TV", "score": 0.2},
            ]
        }
    }

    assert compute_top1_consensus(gmap, {"main": "main"}) == {"main": (2, "tv")}


def test_compute_top1_consensus_is_split_into_named_helpers() -> None:
    source = CANDIDATE_MERGE_PARTS_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("compute_top1_consensus")

    assert "def _candidate_results(" in source
    assert "def _candidate_score(" in source
    assert "def _candidate_identity(" in source
    assert "def _top1_candidate_for_hint(" in source
    assert "_candidate_results(" in func_source
    assert "_top1_candidate_for_hint(" in func_source
    assert "best_score = -1.0" not in func_source
    assert line_count <= 32, f"compute_top1_consensus 现在还有 {line_count} 行，拆分还没到位"
