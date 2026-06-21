from __future__ import annotations

import ast
from pathlib import Path

from domain.tmdb_match import autopick

ROOT = Path(__file__).resolve().parents[2]
AUTOPICK_PATH = ROOT / "domain/tmdb_match/autopick.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_query_profile_marks_short_generic_titles_as_collision_risky() -> None:
    profile = autopick._build_query_profile("Love Story")

    assert profile.token_count == 2
    assert profile.tokens == ["love", "story"]
    assert profile.collision_risky is True


def test_autopick_source_is_split_into_named_helper_paths() -> None:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("should_auto_pick")

    assert "def _build_query_profile(" in source
    assert "def _should_block_share_flow_candidate(" in source
    assert "def _allow_share_flow_fast_path(" in source
    assert "def _allow_base_rules(" in source
    assert "def _resolve_perfect_tie(" in source
    assert "profile = _build_query_profile(" in func_source
    assert "if _should_block_share_flow_candidate(" in func_source
    assert "fast_path = _allow_share_flow_fast_path(" in func_source
    assert "base_pick = _allow_base_rules(" in func_source
    assert "return _resolve_perfect_tie(" in func_source
    assert line_count <= 160, f"should_auto_pick 现在还有 {line_count} 行，拆分还没到位"


def test_should_auto_pick_facade_order_is_stable() -> None:
    func_source, _ = _get_function_source("should_auto_pick")

    assert func_source.index("profile = _build_query_profile(") < func_source.index("share_flow = _build_share_flow_signals(")
    assert func_source.index("share_flow = _build_share_flow_signals(") < func_source.index("if _should_block_share_flow_candidate(")
    assert func_source.index("if _should_block_share_flow_candidate(") < func_source.index("fast_path = _allow_share_flow_fast_path(")
    assert func_source.index("fast_path = _allow_share_flow_fast_path(") < func_source.index("base_pick = _allow_base_rules(")
    assert func_source.index("base_pick = _allow_base_rules(") < func_source.index("return _resolve_perfect_tie(")


def test_allow_base_rules_is_split_into_named_rule_helpers() -> None:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_allow_base_rules")

    assert "def _candidate_vote_count(" in source
    assert "def _allow_single_candidate_base_rule(" in source
    assert "def _allow_multi_candidate_gap_rule(" in source
    assert "def _allow_vote_prior_gap_rule(" in source
    assert "_allow_single_candidate_base_rule(" in func_source
    assert "_allow_multi_candidate_gap_rule(" in func_source
    assert "_allow_vote_prior_gap_rule(" in func_source
    assert "vote_a = float" not in func_source
    assert line_count <= 18, f"_allow_base_rules 现在还有 {line_count} 行，拆分还没到位"
