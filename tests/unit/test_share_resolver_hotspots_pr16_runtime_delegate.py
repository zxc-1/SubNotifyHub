from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from tests.helpers.share_resolver_builders import build_autopick_context_payload
from tests.unit.share_resolver_hotspots_pr16_support import _get_function_source, _read_source


def _install_integration_support_stubs(
    monkeypatch: pytest.MonkeyPatch,
    integration_support: Any,
    seen: dict[str, Any],
    marker: Any,
) -> None:
    class _MarkerContext:
        def to_dict(self) -> dict[str, Any]:
            return {"context": "shared-state"}

    def _fake_hint_pack_state_from_payload(payload: dict[str, Any]) -> Any:
        seen["payload"] = payload
        return marker

    def _fake_compute_evidence_level(**kwargs: Any) -> tuple[int, str]:
        seen["evidence_kwargs"] = kwargs
        return 3, "L3:shared"

    def _fake_detect_multi_season_markers(**kwargs: Any) -> dict[str, Any]:
        seen["multi_kwargs"] = kwargs
        return {"is_multi_season": True, "preferred_season": 2}

    def _fake_detect_mixed_content(**kwargs: Any) -> dict[str, Any]:
        seen["mixed_kwargs"] = kwargs
        return {"is_mixed": False}

    def _fake_detect_part_markers(*args: Any, **_kwargs: Any) -> dict[str, Any]:
        seen["part_args"] = args
        return {"is_part_movie": False}

    def _fake_compute_collision_risk(title: str) -> dict[str, Any]:
        seen["collision_title"] = title
        return {"collision_risky": True, "matched_words": ["shared"]}

    def _fake_detect_bilingual_evidence(**kwargs: Any) -> dict[str, Any]:
        seen["bilingual_kwargs"] = kwargs
        return {"has_bilingual": True}

    def _fake_build_autopick_context_from_dict(ctx_dict: dict[str, Any]) -> Any:
        seen["ctx_dict"] = ctx_dict
        return _MarkerContext()

    monkeypatch.setattr(integration_support, "hint_pack_state_from_payload", _fake_hint_pack_state_from_payload, raising=False)
    monkeypatch.setattr(integration_support, "compute_evidence_level", _fake_compute_evidence_level, raising=False)
    monkeypatch.setattr(integration_support, "detect_multi_season_markers", _fake_detect_multi_season_markers, raising=False)
    monkeypatch.setattr(integration_support, "detect_mixed_content", _fake_detect_mixed_content, raising=False)
    monkeypatch.setattr(integration_support, "detect_part_markers", _fake_detect_part_markers, raising=False)
    monkeypatch.setattr(integration_support, "compute_collision_risk", _fake_compute_collision_risk, raising=False)
    monkeypatch.setattr(integration_support, "detect_bilingual_evidence", _fake_detect_bilingual_evidence, raising=False)
    monkeypatch.setattr(
        integration_support,
        "build_autopick_context_from_dict",
        _fake_build_autopick_context_from_dict,
        raising=False,
    )


def _assert_integration_support_seen(seen: dict[str, Any], result: dict[str, Any]) -> None:
    assert result["context"] == {"context": "shared-state"}
    assert seen["payload"] == {
        "hints_main": ["raw-main"],
        "hints_msg": ["raw-msg"],
        "q_title": "原始标题",
        "q_year": 1999,
        "share_title": "raw-share",
        "filename": "raw-file.mkv",
        "standard_rate": 0.1,
        "episode_set": [9],
        "count_mismatch": False,
        "video_samples": ["raw-1.mkv"],
    }
    assert seen["evidence_kwargs"] == {
        "has_video_samples": True,
        "video_sample_count": 2,
        "standard_rate": 0.75,
        "has_episode_pattern": True,
        "count_mismatch": True,
    }
    assert seen["multi_kwargs"] == {
        "share_title": "共享分享标题",
        "filename": "shared-file.mkv",
        "video_samples": ["shared-1.mkv", "shared-2.mkv"],
    }
    assert seen["mixed_kwargs"] == {
        "share_title": "共享分享标题",
        "filename": "shared-file.mkv",
        "video_samples": ["shared-1.mkv", "shared-2.mkv"],
    }
    assert seen["part_args"] == ("共享分享标题", "shared-file.mkv")
    assert seen["collision_title"] == "共享标题"
    assert seen["bilingual_kwargs"] == {
        "hints_main": ["shared-main"],
        "hints_msg": ["shared-msg"],
        "share_title": "共享分享标题",
    }
    assert seen["ctx_dict"] == build_autopick_context_payload(
        evidence_level=result["evidence_level"],
        selected_hints_count=2,
        has_main_hint=True,
        support_count=2,
        support_main=1,
        support_weight=3,
        standard_rate=0.75,
        episode_count=3,
        episode_score=0.0,
        count_mismatch=True,
        query_title="共享标题",
        query_year=2025,
        force_media_type=None,
        video_samples=["shared-1.mkv", "shared-2.mkv"],
    )


def _install_finalize_branch_stubs(
    monkeypatch: pytest.MonkeyPatch,
    flow_finalize: Any,
    seen: dict[str, Any],
    marker: Any,
) -> tuple[Any, Any]:
    def _fake_finalize_branch_state_from_payload(payload: dict[str, Any]) -> Any:
        seen["payload"] = payload
        return marker

    async def _fake_finalize_func(**kwargs: Any) -> dict[str, Any]:
        seen["finalize_kwargs"] = kwargs
        return {"ok": True, "tmdb_id": 42, "media_type": "tv"}

    def _fake_emit_finish(*_args: Any, **kwargs: Any) -> None:
        seen["emit_kwargs"] = kwargs

    class _Biz:
        def step(self, *_args: Any, **kwargs: Any) -> None:
            seen["biz_step"] = kwargs

    monkeypatch.setattr(
        flow_finalize,
        "finalize_branch_state_from_payload",
        _fake_finalize_branch_state_from_payload,
        raising=False,
    )
    monkeypatch.setattr(flow_finalize, "_emit_finish", _fake_emit_finish, raising=False)
    return _fake_finalize_func, _Biz()


def _build_raw_branch_result() -> dict[str, Any]:
    return {
        "kind": "persist",
        "from_source": "raw-source",
        "used_title": "raw-title",
        "used_year": 2001,
        "used_mt": "movie",
        "used_season": 9,
        "cands_all": [],
        "cands_show": [],
        "picked": None,
        "ok_pick": False,
        "auto_strength": "weak",
        "decision": "need_manual_pick",
        "decision_code": "RAW",
        "note": "raw-note",
        "finish_tmdb_id": 9,
        "finish_media_type": "movie",
    }


def _assert_finalize_branch_seen(seen: dict[str, Any], result: dict[str, Any]) -> None:
    assert seen["payload"] == _build_raw_branch_result()
    assert seen["biz_step"] == {
        "i": 7,
        "total": 7,
        "已自动选择": True,
        "自动强度": "strong",
        "决策": "auto_bind",
    }
    assert seen["finalize_kwargs"] == {
        "from_source": "shared-source",
        "chat_id": 1,
        "user_id": 2,
        "share_url": "https://115.com/s/demo",
        "share_code": "demo",
        "receive_code": "pw",
        "file_sig": "sig-demo",
        "share_title": "原始分享标题",
        "filename": "raw.mkv",
        "hint_name": "raw-hint",
        "q_title": "原始查询",
        "q_year": 1999,
        "used_title": "共享标题",
        "used_year": 2024,
        "used_mt": "tv",
        "used_season": 2,
        "force_mt": "tv",
        "evidence_temp_unavailable": True,
        "evidence_weak": True,
        "evidence_level": 3,
        "evidence_level_desc": "L3",
        "has_msg_hints": True,
        "decision_trace": [],
        "cands_all": [{"tmdb_id": 42}],
        "cands_show": [{"tmdb_id": 42}],
        "picked": {"tmdb_id": 42, "media_type": "tv"},
        "ok_pick": True,
        "auto_strength": "strong",
        "decision": "auto_bind",
        "decision_code": "AUTO_BIND_STRONG_EQ",
    }
    assert seen["emit_kwargs"] == {
        "note": "共享收尾说明",
        "biz": seen["emit_kwargs"]["biz"],
        "tmdb_id": 42,
        "media_type": "tv",
        "decision": "auto_bind",
        "decision_code": "AUTO_BIND_STRONG_EQ",
    }
    assert result == {"ok": True, "tmdb_id": 42, "media_type": "tv"}


def test_runtime_delegate_source_does_not_import_deprecated_integration_facade() -> None:
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))

    deprecated_imports = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "application.usecases.share_resolver"
        for alias in node.names
        if alias.name == "integration"
    ]

    assert deprecated_imports == []


@pytest.mark.asyncio
async def test_integration_resolve_share_to_tmdb_optimized_uses_shared_hint_pack_state_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import application.usecases.share_resolver.integration_support as integration_support
    from application.usecases.share_resolver.flow_types import HintPackState

    seen: dict[str, Any] = {}
    marker = HintPackState(
        hints_main=["shared-main"],
        hints_msg=["shared-msg"],
        q_title="共享标题",
        q_year=2025,
        standard_rate=0.75,
        episode_set=[1, 2, 3],
        count_mismatch=True,
        share_title="共享分享标题",
        filename="shared-file.mkv",
        video_samples=["shared-1.mkv", "shared-2.mkv"],
    )
    _install_integration_support_stubs(monkeypatch, integration_support, seen, marker)

    result = await integration_support.resolve_share_to_tmdb_optimized(
        share_code="demo",
        receive_code="",
        hint_pack={
            "hints_main": ["raw-main"],
            "hints_msg": ["raw-msg"],
            "q_title": "原始标题",
            "q_year": 1999,
            "share_title": "raw-share",
            "filename": "raw-file.mkv",
            "standard_rate": 0.1,
            "episode_set": [9],
            "count_mismatch": False,
            "video_samples": ["raw-1.mkv"],
        },
        debug_mode=False,
    )
    _assert_integration_support_seen(seen, result)


def test_decide_entry_wrappers_use_runtime_module_delegate() -> None:
    decide_source = _read_source("application/usecases/share_resolver/decide.py")

    assert "from . import decision_rules" not in decide_source
    assert 'import_module("application.usecases.share_resolver.decision_rules")' in decide_source
    assert "compat_decision_ports_runtime" not in decide_source
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_run_initial_decision_rules",
    )
    assert "mod = _decision_rules_module()" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_run_initial_decision_rules",
    )
    assert "return mod.run_initial_decision_rules(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_run_initial_decision_rules",
    )
    assert "return await mod.decide_best_candidate(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_decide_best_candidate_impl",
    )
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_decide_best_candidate_impl",
    )
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_decide_best_candidate_impl",
    )
    assert "return await mod.decide_best_candidate(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "decide_best_candidate",
    )
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "decide_best_candidate",
    )
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "decide_best_candidate",
    )


def test_decide_helper_wrappers_forward_to_runtime_module_exports() -> None:
    decide_source = _read_source("application/usecases/share_resolver/decide.py")

    assert "return _decision_rules_module()._build_auto_pick_context(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_build_auto_pick_context",
    )
    assert "return _decision_rules_module()._empty_decision_result(cands_all)" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_empty_decision_result",
    )
    assert "return _decision_rules_module()._pick_auto_candidate(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_pick_auto_candidate",
    )
    assert "return _decision_rules_module()._ui_candidate_count(cands_show_count, cands_all)" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_ui_candidate_count",
    )
    assert "return _decision_rules_module()._build_decision_result(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_build_decision_result",
    )
    assert "return _decision_rules_module()._apply_auto_strength_rules(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_apply_auto_strength_rules",
    )
    assert "return _decision_rules_module()._apply_evidence_gate(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_apply_evidence_gate",
    )
    assert "return _decision_rules_module()._compute_auto_metrics(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_compute_auto_metrics",
    )
    assert "return mod._episode_aware_fastpass(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_episode_aware_fastpass",
    )
    assert "return _decision_rules_module()._mk_scored_candidates(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_mk_scored_candidates",
    )
    assert "return await mod._maybe_fill_top_year_and_repick(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_fill_top_year_and_repick",
    )
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_fill_top_year_and_repick",
    )
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_fill_top_year_and_repick",
    )
    assert "return await mod._maybe_rescore_top_candidates(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_rescore_top_candidates",
    )
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_rescore_top_candidates",
    )
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_rescore_top_candidates",
    )
    assert "return await mod._single_candidate_auto_upgrade(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_single_candidate_auto_upgrade",
    )
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_single_candidate_auto_upgrade",
    )
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_single_candidate_auto_upgrade",
    )
    assert "return _decision_rules_module()._maybe_apply_strong_eq(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_apply_strong_eq",
    )
    assert "return _decision_rules_module()._maybe_enable_weak_single_auto_subscribe(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_maybe_enable_weak_single_auto_subscribe",
    )
    assert "return _decision_rules_module()._resolve_decision_name(" in _get_function_source(
        "application/usecases/share_resolver/decide.py",
        "_resolve_decision_name",
    )
    assert "def __getattr__(name: str):" in decide_source
    assert "_DECISION_RULES_EXPORTS" in decide_source
    assert "_COLLISION_TOKENS = {" not in decide_source
    assert "class CandidateShim" not in decide_source
    assert "def _infer_year_from_title(" not in decide_source
    assert "def _get_coverage(" not in decide_source
    assert "def _score_eff(" not in decide_source
    assert "def _is_collision_risky(" not in decide_source
    assert "class SingleCandidateUpgradeResult" not in decide_source


def test_decision_rules_runtime_module_keeps_owner_boundaries() -> None:
    decision_rules_source = _read_source("application/usecases/share_resolver/decision_rules.py")

    assert "from . import decide as decide_module" not in decision_rules_source
    assert 'import_module("application.usecases.share_resolver.decide")' not in decision_rules_source
    assert "import_module(" not in decision_rules_source
    assert "from .decision_policy import (" in decision_rules_source
    assert "from .decision_ports import _tmdb_matcher" in decision_rules_source
    assert "from .decision_result import (" in decision_rules_source
    assert "ok_pick = tmdb_matcher_factory().should_auto_pick(" in _get_function_source(
        "application/usecases/share_resolver/decision_rules.py",
        "_run_initial_decision_rules",
    )
    assert "from .decide import logger" not in decision_rules_source
    assert "get_biz_logger_adapter(__name__)" in decision_rules_source
    assert "def _build_auto_pick_context(" not in decision_rules_source
    assert "def _apply_auto_strength_rules(" not in decision_rules_source
    assert "def _apply_evidence_gate(" not in decision_rules_source
    assert "def _compute_auto_metrics(" not in decision_rules_source
    assert "def _episode_aware_fastpass(" not in decision_rules_source
    assert "def _mk_scored_candidates(" not in decision_rules_source
    assert "async def _maybe_fill_top_year_and_repick(" not in decision_rules_source
    assert "async def _maybe_rescore_top_candidates(" not in decision_rules_source
    assert "class SingleCandidateUpgradeResult" not in decision_rules_source
    assert "async def _single_candidate_auto_upgrade(" not in decision_rules_source
    assert "def _maybe_apply_strong_eq(" not in decision_rules_source
    assert "def _maybe_enable_weak_single_auto_subscribe(" not in decision_rules_source
    assert "def _resolve_decision_name(" not in decision_rules_source
    assert "def _tmdb_matcher(" not in decision_rules_source


def test_runtime_delegate_owner_modules_keep_extracted_implementations() -> None:
    decision_policy_source = _read_source("application/usecases/share_resolver/decision_policy.py")
    decision_ports_source = _read_source("application/usecases/share_resolver/decision_ports.py")
    decision_result_source = _read_source("application/usecases/share_resolver/decision_result.py")

    assert "def _episode_aware_fastpass(" in decision_policy_source
    assert "def _mk_scored_candidates(" in decision_policy_source
    assert "async def _maybe_fill_top_year_and_repick(" in decision_policy_source
    assert "async def _maybe_rescore_top_candidates(" in decision_policy_source
    assert "class SingleCandidateUpgradeResult" in decision_policy_source
    assert "async def _single_candidate_auto_upgrade(" in decision_policy_source
    assert "def _maybe_apply_strong_eq(" in decision_policy_source
    assert "def _maybe_enable_weak_single_auto_subscribe(" in decision_policy_source
    assert "def _build_auto_pick_context(" in decision_result_source
    assert "def _apply_auto_strength_rules(" in decision_result_source
    assert "def _apply_evidence_gate(" in decision_result_source
    assert "def _compute_auto_metrics(" in decision_result_source
    assert "def _resolve_decision_name(" in decision_result_source
    assert "def _tmdb_matcher(" in decision_ports_source


@pytest.mark.asyncio
async def test_flow_finalize_finalize_share_resolution_uses_shared_branch_state_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_finalize
    from application.usecases.share_resolver.flow_types import FinalizeBranchState, ResolveShareCommand, ResolveShareState

    marker = FinalizeBranchState(
        kind="persist",
        note="共享收尾说明",
        from_source="shared-source",
        used_title="共享标题",
        used_year=2024,
        used_mt="tv",
        used_season=2,
        cands_all=[{"tmdb_id": 42}],
        cands_show=[{"tmdb_id": 42}],
        picked={"tmdb_id": 42, "media_type": "tv"},
        ok_pick=True,
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO_BIND_STRONG_EQ",
        finish_tmdb_id=42,
        finish_media_type="tv",
    )
    seen: dict[str, Any] = {}
    finalize_func, biz = _install_finalize_branch_stubs(monkeypatch, flow_finalize, seen, marker)

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(
        share_code="demo",
        receive_code="pw",
        share_code_hash="hash-demo",
        file_sig="sig-demo",
        share_title="原始分享标题",
        filename="raw.mkv",
        hint_name="raw-hint",
        q_title="原始查询",
        q_year=1999,
        used_title="raw-used",
        used_year=1998,
        used_mt="movie",
        used_season=1,
        force_mt="tv",
        evidence_temp_unavailable=True,
        evidence_weak=True,
        evidence_level=3,
        evidence_level_desc="L3",
        hints_msg=["msg"],
        trace_id="trace-demo",
    )

    result = await flow_finalize.finalize_share_resolution(
        command,
        state,
        branch_result=_build_raw_branch_result(),
        finalize_func=finalize_func,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=biz,
    )
    _assert_finalize_branch_seen(seen, result)
