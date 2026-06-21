from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver import tmdb_stage_a

ROOT = Path(__file__).resolve().parents[2]
TMDB_STAGE_A_PATH = ROOT / "application/usecases/share_resolver/tmdb_stage_a.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = TMDB_STAGE_A_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_build_locked_pack_skips_invalid_picked_when_candidates_have_valid_lock() -> None:
    pack = tmdb_stage_a.build_locked_pack(
        hint="Dune (2024)",
        guess={
            "locked_tmdb_id": 1001,
            "lock_reason": "external_id_find",
            "lock_external_id": "tt1001",
            "lock_provider": "imdb",
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "candidates": [
                {"tmdb_id": "1001", "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.99},
            ],
            "picked": {"tmdb_id": "bad-id", "title": "Stale invalid picked"},
        },
        lock_stage="stage_a",
        hint_src={"Dune (2024)": "main"},
        has_main_hint=True,
        force_mt="movie",
        season_hint_eff=None,
    )

    assert pack["locked"] is True
    assert pack["locked_tmdb_id"] == 1001
    assert pack["cands_all"][0]["tmdb_id"] == "1001"
    assert pack["used_title"] == "Dune"


def test_build_locked_pack_skips_bad_candidate_without_dropping_valid_candidates() -> None:
    pack = tmdb_stage_a.build_locked_pack(
        hint="Dune (2024)",
        guess={
            "locked_tmdb_id": 1001,
            "lock_reason": "external_id_find",
            "lock_external_id": "tt1001",
            "lock_provider": "imdb",
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "candidates": [
                {"tmdb_id": "bad-id", "title": "Bad stale candidate"},
                {"tmdb_id": "1001", "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.99},
            ],
        },
        lock_stage="stage_a",
        hint_src={"Dune (2024)": "main"},
        has_main_hint=True,
        force_mt="movie",
        season_hint_eff=None,
    )

    assert pack["locked"] is True
    assert pack["locked_tmdb_id"] == 1001
    assert pack["cands_all"] == [
        {
            "tmdb_id": "1001",
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "score": 0.99,
            "_locked": True,
            "_lock_reason": "external_id_find",
        }
    ]
    assert pack["used_title"] == "Dune"


def test_decide_stage_b_ignores_bad_candidate_scores_when_valid_stage_a_is_stable() -> None:
    should_run_stage_b, skip_reason = tmdb_stage_a.decide_stage_b(
        primary_hint="Dune (2024)",
        gmap={
            "Dune (2024)": {
                "title": "Dune",
                "candidates": [
                    {"tmdb_id": 0, "title": "Bad stale candidate", "score": "not-a-score", "coverage": "bad"},
                    {"tmdb_id": 1001, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.99, "coverage": 0.96},
                ],
            }
        },
        strict_year=None,
        q_year=2024,
        bilingual_main=False,
    )

    assert should_run_stage_b is False
    assert skip_reason == ""


def test_build_locked_pack_is_split_into_named_helpers() -> None:
    source = TMDB_STAGE_A_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("build_locked_pack")

    assert "def _locked_tmdb_id(" in source
    assert "def _locked_candidates(" in source
    assert "def _picked_locked_candidate(" in source
    assert "def _locked_pack_used_fields(" in source
    assert "_locked_candidates(" in func_source
    assert "_picked_locked_candidate(" in func_source
    assert "_locked_pack_used_fields(" in func_source
    assert 'for candidate in guess.get("candidates")' not in func_source
    assert "picked_tid = 0" not in func_source
    assert line_count <= 28, f"build_locked_pack 现在还有 {line_count} 行，拆分还没到位"
