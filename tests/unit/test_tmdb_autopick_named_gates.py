from __future__ import annotations

import ast
from pathlib import Path

from domain.tmdb_match.autopick import QueryProfile, ShareFlowSignals, collect_share_flow_gate_trace
from domain.tmdb_match.autopick_rules import SHARE_FLOW_HOTSPOT_CHECKLIST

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


def test_share_flow_blockers_are_split_into_named_gates() -> None:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")

    assert "count_mismatch_guard" in source
    assert "query_year_guard" in source
    assert "consensus_guard" in source
    assert "main_hint_guard" in source
    assert "media_type_guard" in source
    assert "ambiguity_guard" in source


def test_should_block_share_flow_candidate_uses_named_gate_sequence() -> None:
    func_source, _ = _get_function_source("_should_block_share_flow_candidate")

    assert "for gate in SHARE_FLOW_BLOCK_GATES" in func_source


def test_share_flow_block_gate_tuple_order_is_stable() -> None:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")
    tuple_source = source.split("SHARE_FLOW_BLOCK_GATES", 1)[1].split(")", 1)[0]

    assert tuple_source.index("count_mismatch_guard") < tuple_source.index("query_year_guard")
    assert tuple_source.index("query_year_guard") < tuple_source.index("consensus_guard")
    assert tuple_source.index("consensus_guard") < tuple_source.index("main_hint_guard")
    assert tuple_source.index("main_hint_guard") < tuple_source.index("media_type_guard")
    assert tuple_source.index("media_type_guard") < tuple_source.index("ambiguity_guard")


def test_share_flow_gate_trace_surface_exposes_stable_gate_names() -> None:
    profile = QueryProfile(
        title="Some Show",
        token_count=2,
        tokens=["some", "show"],
        collision_risky=False,
    )
    share_flow = ShareFlowSignals(
        best=0.91,
        second_score=0.70,
        best_cov=0.79,
        second_cov=0.20,
        selected_hints_count=1,
        has_main_hint=True,
        force_media_type="",
        standard_rate=0.0,
        episode_count=0,
        episode_best_count=0,
        count_mismatch=True,
        query_year=None,
        support_count=1,
        support_weight=1,
        support_main=1,
        top1_support_count=0,
        top1_support_weight=0,
        top1_support_main=0,
        require_consensus=False,
        effective_support=1,
        effective_weight=1,
        effective_main=1,
        media_type="tv",
        candidate_year=None,
        title_year=None,
        episode_score=0.0,
    )

    trace = collect_share_flow_gate_trace(share_flow, profile)

    assert trace["evaluated_gates"]
    assert trace["evaluated_gates"][0] == "count_mismatch_guard"
    assert trace["blocked_by"] in {
        None,
        "count_mismatch_guard",
        "query_year_guard",
        "consensus_guard",
        "main_hint_guard",
        "media_type_guard",
        "ambiguity_guard",
    }


def test_named_gates_are_reflected_in_minimal_hotspot_checklist() -> None:
    assert SHARE_FLOW_HOTSPOT_CHECKLIST["gate_names"] == [
        "count_mismatch_guard",
        "query_year_guard",
        "consensus_guard",
        "main_hint_guard",
        "media_type_guard",
        "ambiguity_guard",
    ]
