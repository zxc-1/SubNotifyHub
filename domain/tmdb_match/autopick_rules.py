from __future__ import annotations

from typing import Any

from domain.tmdb_match.autopick import QueryProfile, ShareFlowSignals


def _rule_metadata() -> tuple[dict[str, str], ...]:
    return (
        {
            "gate": "count_mismatch_guard",
            "reason": "集数/提示数量不一致时，必须先卡掉明显弱匹配。",
            "severity": "high",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
        {
            "gate": "query_year_guard",
            "reason": "查询年份与候选年份冲突时，不能靠模糊高分硬冲。",
            "severity": "high",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
        {
            "gate": "consensus_guard",
            "reason": "多 hint 共识不足时，拦住假高分单点命中。",
            "severity": "high",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
        {
            "gate": "main_hint_guard",
            "reason": "主 hint 缺少支持权重时，避免误把旁路样本当主结果。",
            "severity": "medium",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
        {
            "gate": "media_type_guard",
            "reason": "TV / Movie 被 force_media_type 明示时，不允许跨类型自动选中。",
            "severity": "medium",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
        {
            "gate": "ambiguity_guard",
            "reason": "短 query 或 collision-risky query 必须抬高命中门槛。",
            "severity": "high",
            "owner": "domain policy",
            "hotspot": "tmdb_autopick_share_flow",
        },
    )


SHARE_FLOW_BLOCK_RULE_MATRIX: tuple[dict[str, str], ...] = _rule_metadata()

SHARE_FLOW_HOTSPOT_CHECKLIST: dict[str, Any] = {
    "hotspot": "tmdb_autopick_share_flow",
    "owner": "domain policy",
    "rule_count": len(SHARE_FLOW_BLOCK_RULE_MATRIX),
    "gate_names": [row["gate"] for row in SHARE_FLOW_BLOCK_RULE_MATRIX],
    "primary_trace_surface": "collect_share_flow_gate_trace",
    "matrix_source": "domain.tmdb_match.autopick_rules",
    "scorecard_tool": "tools.hotspot_scorecard",
}


def collect_share_flow_rule_matrix(
    share_flow: ShareFlowSignals | None,
    profile: QueryProfile,
) -> list[dict[str, Any]]:
    from domain.tmdb_match.autopick import SHARE_FLOW_BLOCK_GATES

    gate_map = {gate.__name__: gate for gate in SHARE_FLOW_BLOCK_GATES}
    blocked = False
    rows: list[dict[str, Any]] = []
    for row in SHARE_FLOW_BLOCK_RULE_MATRIX:
        gate_name = row["gate"]
        gate = gate_map[gate_name]
        triggered = bool(share_flow and gate(share_flow, profile))
        row_payload = dict(row)
        row_payload["triggered"] = triggered
        row_payload["blocked"] = triggered and not blocked
        if triggered and not blocked:
            blocked = True
        rows.append(row_payload)
    return rows


__all__ = [
    "SHARE_FLOW_BLOCK_RULE_MATRIX",
    "SHARE_FLOW_HOTSPOT_CHECKLIST",
    "collect_share_flow_rule_matrix",
]
