from __future__ import annotations

from application.usecases.share_resolver.decision_result_builder import build_decision_result, empty_decision_result


def test_build_decision_result_treats_invalid_numeric_fields_as_defaults() -> None:
    result = build_decision_result(
        ok_pick=True,
        picked={"tmdb_id": 42},
        auto_strength="strong",
        decision="auto_bind",
        decision_code="",
        cands_all=[{"tmdb_id": 42}],
        auto_score=object(),
        auto_cov="bad-cov",
        auto_gap=None,
        gated=False,
        evidence_level=object(),
        evidence_level_desc=None,
    )

    assert result["auto_score"] == 0.0
    assert result["auto_cov"] == 0.0
    assert result["auto_gap"] == 0.0
    assert result["evidence_level"] == 0


def test_empty_decision_result_drops_non_list_candidate_payloads() -> None:
    assert empty_decision_result(object())["cands_all"] == []
    assert empty_decision_result({"tmdb_id": 42})["cands_all"] == []
