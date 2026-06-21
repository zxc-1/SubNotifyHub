from __future__ import annotations

from typing import Any

from core.suppress import safe_float, safe_int


def _candidate_list(cands_all: Any) -> list[Any]:
    return list(cands_all) if isinstance(cands_all, list) else []


def empty_decision_result(cands_all: Any) -> dict[str, Any]:
    return {
        "ok_pick": False,
        "picked": None,
        "auto_strength": "weak",
        "decision": "need_manual_pick",
        "decision_code": "",
        "cands_all": _candidate_list(cands_all),
        "auto_score": 0.0,
        "auto_cov": 0.0,
        "auto_gap": 0.0,
        "gated": False,
        "evidence_level": 0,
        "evidence_level_desc": "",
    }


def build_decision_result(
    *,
    ok_pick: Any,
    picked: Any,
    auto_strength: Any,
    decision: Any,
    decision_code: Any,
    cands_all: Any,
    auto_score: Any,
    auto_cov: Any,
    auto_gap: Any,
    gated: Any,
    evidence_level: Any,
    evidence_level_desc: Any,
) -> dict[str, Any]:
    return {
        "ok_pick": bool(ok_pick),
        "picked": picked,
        "auto_strength": str(auto_strength or "weak"),
        "decision": str(decision),
        "decision_code": str(decision_code or ""),
        "cands_all": cands_all,
        "auto_score": safe_float(auto_score, default=0.0) or 0.0,
        "auto_cov": safe_float(auto_cov, default=0.0) or 0.0,
        "auto_gap": safe_float(auto_gap, default=0.0) or 0.0,
        "gated": bool(gated),
        "evidence_level": safe_int(evidence_level, default=0) or 0,
        "evidence_level_desc": str(evidence_level_desc or ""),
    }


__all__ = ["build_decision_result", "empty_decision_result"]
