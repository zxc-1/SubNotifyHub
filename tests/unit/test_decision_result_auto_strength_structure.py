from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver import decision_result

ROOT = Path(__file__).resolve().parents[2]
DECISION_RESULT_PATH = ROOT / "application/usecases/share_resolver/decision_result.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = DECISION_RESULT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def _strength(**overrides):  # type: ignore[no-untyped-def]
    kwargs = {
        "ok_pick": True,
        "strong_eq": False,
        "weak_single_auto_sub": False,
        "cands_all": [
            {"tmdb_id": 1, "media_type": "movie"},
            {"tmdb_id": 2, "media_type": "movie"},
        ],
        "q_title": "Dune Messiah",
        "used_title": "Dune Messiah",
        "q_year": 2024,
        "auto_year": 2024,
        "force_mt": "movie",
        "picked": {"tmdb_id": 1, "media_type": "movie"},
        "auto_gap": 0.50,
    }
    kwargs.update(overrides)
    return decision_result._apply_auto_strength_rules(**kwargs)


def test_build_auto_pick_context_treats_invalid_numeric_fields_as_defaults() -> None:
    ctx = decision_result._build_auto_pick_context(
        q_title="Dune",
        used_title="",
        q_year=None,
        force_mt=None,
        selected_hints_count="bad-count",
        has_main_hint=True,
        standard_rate="bad-rate",
        episode_set=None,
        episode_best_files=None,
        episode_dup_count="bad-dup-count",
        count_mismatch=False,
    )

    assert ctx["selected_hints_count"] == 0
    assert ctx["require_consensus"] is False
    assert ctx["standard_rate"] == 0.0
    assert ctx["episode_dup_count"] == 0


def test_apply_auto_strength_rules_keeps_existing_downgrade_matrix() -> None:
    assert _strength() == "strong"
    assert _strength(ok_pick=False) == "weak"
    assert _strength(strong_eq=True) == "medium"
    assert _strength(strong_eq=True, weak_single_auto_sub=True) == "weak"
    assert _strength(cands_all=[{"tmdb_id": 1}], auto_gap=0.0) == "weak"
    assert _strength(q_year=2024, auto_year=None) == "weak"
    assert _strength(force_mt="tv", picked={"tmdb_id": 1, "media_type": "movie"}) == "weak"
    assert _strength(q_title="A") == "weak"


def test_apply_auto_strength_rules_treats_invalid_gap_as_zero() -> None:
    cands_all = [{"tmdb_id": idx, "media_type": "movie"} for idx in range(decision_result.DECIDE_STRENGTH_MANY_CANDIDATES)]
    assert _strength(cands_all=cands_all, auto_gap="bad-gap") == "weak"


def test_apply_auto_strength_rules_treats_invalid_year_inputs_as_weak() -> None:
    assert _strength(auto_year="bad-year") == "weak"
    assert _strength(q_year="bad-year", auto_year=2024) == "weak"


def test_apply_auto_strength_rules_is_split_into_named_helpers() -> None:
    source = DECISION_RESULT_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_apply_auto_strength_rules")

    assert "def _base_auto_strength(" in source
    assert "def _auto_strength_year_is_weak(" in source
    assert "def _auto_strength_media_type_is_weak(" in source
    assert "def _auto_strength_many_candidates_gap_is_weak(" in source
    assert "def _auto_strength_short_query_is_weak(" in source
    assert "def _should_downgrade_auto_strength(" in source
    assert "_base_auto_strength(" in func_source
    assert "_should_downgrade_auto_strength(" in func_source
    assert "len(cands_all) <= 1" not in func_source
    assert "abs(int(auto_year)" not in func_source
    assert line_count <= 35, f"_apply_auto_strength_rules 现在还有 {line_count} 行，拆分还没到位"
