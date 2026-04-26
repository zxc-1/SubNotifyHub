from __future__ import annotations

from domain.tmdb_match.autopick import QueryProfile, ShareFlowSignals
from domain.tmdb_match.autopick_rules import (
    SHARE_FLOW_BLOCK_RULE_MATRIX,
    SHARE_FLOW_HOTSPOT_CHECKLIST,
    collect_share_flow_rule_matrix,
)


def _sample_profile(*, token_count: int = 2, collision_risky: bool = False) -> QueryProfile:
    return QueryProfile(
        title="Some Show",
        token_count=token_count,
        tokens=["some", "show"],
        collision_risky=collision_risky,
    )


def _sample_share_flow() -> ShareFlowSignals:
    return ShareFlowSignals(
        best=0.91,
        second_score=0.70,
        best_cov=0.79,
        second_cov=0.20,
        selected_hints_count=2,
        has_main_hint=True,
        force_media_type="",
        standard_rate=0.0,
        episode_count=0,
        episode_best_count=0,
        count_mismatch=True,
        query_year=None,
        support_count=1,
        support_weight=1,
        support_main=0,
        top1_support_count=0,
        top1_support_weight=0,
        top1_support_main=0,
        require_consensus=True,
        effective_support=1,
        effective_weight=1,
        effective_main=0,
        media_type="tv",
        candidate_year=None,
        title_year=None,
        episode_score=0.0,
    )


def test_share_flow_rule_matrix_declares_named_gates_with_hotspot_metadata() -> None:
    assert tuple(rule["gate"] for rule in SHARE_FLOW_BLOCK_RULE_MATRIX) == (
        "count_mismatch_guard",
        "query_year_guard",
        "consensus_guard",
        "main_hint_guard",
        "media_type_guard",
        "ambiguity_guard",
    )
    assert all(rule["hotspot"] == "tmdb_autopick_share_flow" for rule in SHARE_FLOW_BLOCK_RULE_MATRIX)
    assert all(rule["owner"] == "domain policy" for rule in SHARE_FLOW_BLOCK_RULE_MATRIX)
    assert {rule["severity"] for rule in SHARE_FLOW_BLOCK_RULE_MATRIX} <= {"high", "medium"}


def test_share_flow_hotspot_checklist_summarizes_rule_surface_without_duplication() -> None:
    checklist = SHARE_FLOW_HOTSPOT_CHECKLIST

    assert checklist["hotspot"] == "tmdb_autopick_share_flow"
    assert checklist["rule_count"] == len(SHARE_FLOW_BLOCK_RULE_MATRIX)
    assert checklist["gate_names"] == [rule["gate"] for rule in SHARE_FLOW_BLOCK_RULE_MATRIX]
    assert checklist["primary_trace_surface"] == "collect_share_flow_gate_trace"
    assert checklist["matrix_source"] == "domain.tmdb_match.autopick_rules"


def test_collect_share_flow_rule_matrix_marks_triggered_and_blocking_rules() -> None:
    rows = collect_share_flow_rule_matrix(_sample_share_flow(), _sample_profile())

    assert rows[0]["gate"] == "count_mismatch_guard"
    assert rows[0]["triggered"] is True
    assert rows[0]["blocked"] is True
    assert all(isinstance(row["triggered"], bool) for row in rows)
    assert sum(1 for row in rows if row["blocked"]) == 1


def test_collect_share_flow_rule_matrix_handles_no_share_flow_without_fake_hits() -> None:
    rows = collect_share_flow_rule_matrix(None, _sample_profile(token_count=1, collision_risky=True))

    assert rows
    assert all(row["triggered"] is False for row in rows)
    assert all(row["blocked"] is False for row in rows)
