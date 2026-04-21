from __future__ import annotations

from typing import Any

import pytest

from tests.helpers.share_resolver_builders import (
    build_autopick_context_payload,
    build_finalize_branch_payload_expectation,
)
from tests.unit.share_resolver_hotspots_pr16_support import _get_function_source, _read_source


@pytest.mark.asyncio
async def test_flow_explicit_resolve_explicit_flow_uses_shared_finalize_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_explicit
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "explicit", "from_source": "shared-explicit"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        flow_explicit,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    async def _fake_tmdb_detail_safe(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"media_type": "movie"}

    class _Biz:
        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared finalize builder path should not warn")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo", explicit_tmdb_id=123)
    state = ResolveShareState(share_code_hash="hash-demo")

    result = await flow_explicit.resolve_explicit_flow(
        command,
        state,
        tmdb_detail_safe_func=_fake_tmdb_detail_safe,
        fetch_share_evidence_func=lambda **_kwargs: (_ for _ in ()).throw(AssertionError("explicit builder test should not fetch evidence")),
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result is marker
    assert seen["kwargs"] == build_finalize_branch_payload_expectation(
        kind="explicit",
        tmdb_id=123,
        media_type="movie",
        from_source="explicit",
        note="✅ 分享识别流程结束（显式 TMDB 分支）",
    )


@pytest.mark.asyncio
async def test_integration_resolve_share_to_tmdb_optimized_uses_shared_autopick_context_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import application.usecases.share_resolver.integration_support as integration_support
    from application.usecases.share_resolver import integration

    seen: dict[str, Any] = {}

    class _MarkerContext:
        def to_dict(self) -> dict[str, Any]:
            return {"context": "shared"}

    def _fake_build_autopick_context_from_dict(ctx_dict: dict[str, Any]) -> Any:
        seen["ctx_dict"] = ctx_dict
        return _MarkerContext()

    monkeypatch.setattr(
        integration_support,
        "build_autopick_context_from_dict",
        _fake_build_autopick_context_from_dict,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "AutoPickContext",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy AutoPickContext builder should not run")),
        raising=False,
    )

    result = await integration.resolve_share_to_tmdb_optimized(
        share_code="demo",
        receive_code="",
        hint_pack={
            "hints_main": ["Dune"],
            "hints_msg": ["msg"],
            "q_title": "Dune",
            "q_year": 2024,
            "share_title": "Dune.2024",
            "filename": "Dune.2024.mkv",
            "standard_rate": 0.8,
            "episode_set": [1, 2],
            "count_mismatch": True,
            "video_samples": ["Dune.S01E01.mkv", "Dune.S01E02.mkv"],
        },
        debug_mode=False,
    )

    assert result["context"] == {"context": "shared"}
    assert seen["ctx_dict"] == build_autopick_context_payload(
        evidence_level=result["evidence_level"],
        selected_hints_count=2,
        has_main_hint=True,
        support_count=2,
        support_main=1,
        support_weight=3,
        standard_rate=0.8,
        episode_count=2,
        episode_score=0.0,
        count_mismatch=True,
        query_title="Dune",
        query_year=2024,
        force_media_type=None,
        video_samples=["Dune.S01E01.mkv", "Dune.S01E02.mkv"],
    )


@pytest.mark.asyncio
async def test_integration_resolve_share_to_tmdb_optimized_uses_shared_hint_pack_state_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import application.usecases.share_resolver.integration_support as integration_support
    from application.usecases.share_resolver import integration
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

    def _fake_hint_pack_state_from_payload(payload: dict[str, Any]) -> HintPackState:
        seen["payload"] = payload
        return marker

    class _MarkerContext:
        def to_dict(self) -> dict[str, Any]:
            return {"context": "shared-state"}

    monkeypatch.setattr(
        integration_support,
        "hint_pack_state_from_payload",
        _fake_hint_pack_state_from_payload,
        raising=False,
    )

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

    monkeypatch.setattr(
        integration_support,
        "compute_evidence_level",
        _fake_compute_evidence_level,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "detect_multi_season_markers",
        _fake_detect_multi_season_markers,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "detect_mixed_content",
        _fake_detect_mixed_content,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "detect_part_markers",
        _fake_detect_part_markers,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "compute_collision_risk",
        _fake_compute_collision_risk,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "detect_bilingual_evidence",
        _fake_detect_bilingual_evidence,
        raising=False,
    )
    monkeypatch.setattr(
        integration_support,
        "build_autopick_context_from_dict",
        _fake_build_autopick_context_from_dict,
        raising=False,
    )

    result = await integration.resolve_share_to_tmdb_optimized(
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
    assert seen["ctx_dict"] == {
        "evidence_level": result["evidence_level"],
        "selected_hints_count": 2,
        "has_main_hint": True,
        "support_count": 2,
        "support_main": 1,
        "support_weight": 3,
        "standard_rate": 0.75,
        "episode_count": 3,
        "episode_score": 0.0,
        "count_mismatch": True,
        "query_title": "共享标题",
        "query_year": 2025,
        "force_media_type": None,
        "video_samples": ["shared-1.mkv", "shared-2.mkv"],
    }


@pytest.mark.asyncio
async def test_persist_finalize_flow_finalize_delegates_to_shared_impl(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import persist_finalize_flow

    seen: dict[str, Any] = {}
    marker = {"ok": True, "decision": "auto_bind"}

    async def _fake_finalize_impl(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(persist_finalize_flow, "_SHARED_FINALIZE", _fake_finalize_impl, raising=False)
    monkeypatch.setattr(
        persist_finalize_flow,
        "_coerce_evidence_level",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy finalize gate should not run in wrapper")),
        raising=False,
    )

    result = await persist_finalize_flow.finalize(
        from_source="auto",
        chat_id=1,
        user_id=2,
        share_url="https://115.com/s/demo",
        share_code="demo",
        receive_code="pw",
        file_sig="sig-demo",
        share_title="分享标题",
        filename="demo.mkv",
        hint_name="hint-demo",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        evidence_temp_unavailable=False,
        evidence_weak=False,
        evidence_level=1,
        evidence_level_desc="L1:weak",
        has_msg_hints=True,
        decision_trace=["start"],
        cands_all=[{"tmdb_id": 1}],
        cands_show=[{"tmdb_id": 1}],
        picked={"tmdb_id": 1},
        ok_pick=True,
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO_BIND_STRONG_EQ",
    )

    assert result is marker
    assert seen["kwargs"] == {
        "from_source": "auto",
        "chat_id": 1,
        "user_id": 2,
        "share_url": "https://115.com/s/demo",
        "share_code": "demo",
        "receive_code": "pw",
        "file_sig": "sig-demo",
        "share_title": "分享标题",
        "filename": "demo.mkv",
        "hint_name": "hint-demo",
        "q_title": "Dune",
        "q_year": 2024,
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": None,
        "force_mt": "movie",
        "evidence_temp_unavailable": False,
        "evidence_weak": False,
        "evidence_level": 1,
        "evidence_level_desc": "L1:weak",
        "has_msg_hints": True,
        "decision_trace": ["start"],
        "cands_all": [{"tmdb_id": 1}],
        "cands_show": [{"tmdb_id": 1}],
        "picked": {"tmdb_id": 1},
        "ok_pick": True,
        "auto_strength": "strong",
        "decision": "auto_bind",
        "decision_code": "AUTO_BIND_STRONG_EQ",
    }


def test_snapshot_and_persist_wrappers_use_runtime_module_delegate() -> None:
    snapshot_source = _read_source("application/usecases/share_resolver/snapshot.py")
    snapshot_function_source = _get_function_source(
        "application/usecases/share_resolver/snapshot.py",
        "fetch_share_evidence",
    )
    snapshot_impl_source = _get_function_source(
        "application/usecases/share_resolver/snapshot.py",
        "_fetch_share_evidence_impl",
    )
    persist_source = _read_source("application/usecases/share_resolver/persist.py")
    persist_function_source = _get_function_source(
        "application/usecases/share_resolver/persist.py",
        "finalize",
    )
    persist_finalize_flow_source = _read_source("application/usecases/share_resolver/persist_finalize_flow.py")
    persist_finalize_flow_function_source = _get_function_source(
        "application/usecases/share_resolver/persist_finalize_flow.py",
        "finalize",
    )

    assert "from . import snapshot_scan_flow" not in snapshot_source
    assert 'import_module("application.usecases.share_resolver.snapshot_scan_flow")' in snapshot_source
    assert "return await _snapshot_scan_flow_module()._fetch_share_evidence_payload(" in snapshot_impl_source
    assert "return await _snapshot_scan_flow_module().fetch_share_evidence(" in snapshot_function_source

    assert 'import_module("application.usecases.share_resolver.persist_finalize_flow")' not in persist_source
    assert "return await _finalize_impl(" in persist_function_source

    assert "from . import persist as _persist_module" not in persist_finalize_flow_source
    assert 'import_module("application.usecases.share_resolver.persist")' in persist_finalize_flow_source
    assert "_SHARED_FINALIZE or vars(_persist_module())" in persist_finalize_flow_function_source
    assert '"finalize"' in persist_finalize_flow_function_source
    assert "_finalize_impl" not in persist_finalize_flow_function_source


def test_decide_and_decision_rules_wrappers_use_runtime_module_delegate() -> None:
    decide_source = _read_source("application/usecases/share_resolver/decide.py")
    decision_rules_source = _read_source("application/usecases/share_resolver/decision_rules.py")
    decision_policy_source = _read_source("application/usecases/share_resolver/decision_policy.py")
    decision_ports_source = _read_source("application/usecases/share_resolver/decision_ports.py")
    decision_result_source = _read_source("application/usecases/share_resolver/decision_result.py")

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
    assert "def __getattr__(name: str):" in _read_source("application/usecases/share_resolver/decide.py")
    assert "_DECISION_RULES_EXPORTS" in _read_source("application/usecases/share_resolver/decide.py")
    assert "_COLLISION_TOKENS = {" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "class CandidateShim" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "def _infer_year_from_title(" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "def _get_coverage(" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "def _score_eff(" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "def _is_collision_risky(" not in _read_source("application/usecases/share_resolver/decide.py")
    assert "class SingleCandidateUpgradeResult" not in _read_source("application/usecases/share_resolver/decide.py")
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
async def test_decision_rules_decide_best_candidate_uses_shared_candidate_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import decision_rules

    seen: dict[str, Any] = {}
    marker = {"decision": "shared-builder", "ok_pick": False}

    def _fake_build_candidate_decision_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    async def _fake_maybe_fill_top_year_and_repick(**kwargs: Any) -> bool:
        return kwargs["ok_pick"]

    async def _fake_maybe_rescore_top_candidates(**kwargs: Any) -> tuple[list[dict[str, Any]], bool]:
        return kwargs["cands_all"], kwargs["ok_pick"]

    monkeypatch.setattr(
        decision_rules,
        "build_candidate_decision_payload",
        _fake_build_candidate_decision_payload,
        raising=False,
    )
    monkeypatch.setattr(
        decision_rules,
        "_run_initial_decision_rules",
        lambda **_kwargs: (3, "movie", object(), 1, True, "AUTO_BIND_STRONG_EQ", True, False),
    )
    monkeypatch.setattr(decision_rules, "_maybe_fill_top_year_and_repick", _fake_maybe_fill_top_year_and_repick)
    monkeypatch.setattr(decision_rules, "_maybe_rescore_top_candidates", _fake_maybe_rescore_top_candidates)
    monkeypatch.setattr(
        decision_rules,
        "_pick_auto_candidate",
        lambda **_kwargs: {"tmdb_id": 42, "media_type": "movie"},
    )
    monkeypatch.setattr(
        decision_rules,
        "_compute_auto_metrics",
        lambda **_kwargs: (0.8, 0.7, 0.1, 2024),
    )
    monkeypatch.setattr(
        decision_rules,
        "_apply_auto_strength_rules",
        lambda **_kwargs: "medium",
    )
    monkeypatch.setattr(
        decision_rules,
        "_apply_evidence_gate",
        lambda **_kwargs: (True, {"tmdb_id": 42}, "medium", 0.8, 0.7, 0.1, False),
    )
    monkeypatch.setattr(
        decision_rules,
        "_resolve_decision_name",
        lambda **_kwargs: "auto_bind",
    )
    monkeypatch.setattr(
        decision_rules,
        "_build_decision_result",
        lambda **_kwargs: {
            "ok_pick": False,
            "picked": None,
            "auto_strength": "weak",
            "decision": "need_manual_pick",
            "decision_code": "AUTO_SUBSCRIBE_WEAK_SINGLE",
            "cands_all": [],
            "auto_score": 0.1,
            "auto_cov": 0.2,
            "auto_gap": 0.3,
            "gated": True,
            "evidence_level": 1,
            "evidence_level_desc": "raw",
        },
    )

    result = await decision_rules.decide_best_candidate(
        cands_all=[{"tmdb_id": 42}],
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        has_main_hint=True,
        selected_hints_count=1,
        evidence_level=3,
        evidence_level_desc="L3",
    )

    assert result is marker
    assert seen["kwargs"] == {
        "ok_pick": False,
        "picked": None,
        "auto_strength": "weak",
        "decision": "need_manual_pick",
        "decision_code": "AUTO_SUBSCRIBE_WEAK_SINGLE",
        "cands_all": [],
        "auto_score": 0.1,
        "auto_cov": 0.2,
        "auto_gap": 0.3,
        "gated": True,
        "evidence_level": 1,
        "evidence_level_desc": "raw",
    }


@pytest.mark.asyncio
async def test_tmdb_lookup_flow_build_candidate_sets_flow_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import tmdb_lookup_flow, tmdb_lookup_parts

    seen: dict[str, Any] = {}
    marker = {"cands_all": [{"tmdb_id": 1}]}

    async def _fake_impl(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(tmdb_lookup_parts, "build_candidate_sets_flow", _fake_impl)

    result = await tmdb_lookup_flow.build_candidate_sets_flow(
        hints_main=["a"],
        hints_msg=["b"],
        hints_extra=["c"],
        hints2=["d"],
        q_title="foo",
        q_year=2024,
        force_mt="tv",
        season_hint_eff=1,
        episode_set=[1, 2],
        cached_fp_tid=7,
        seed_candidates=[{"tmdb_id": 7}],
    )

    assert result is marker
    assert seen["args"] == ()
    assert seen["kwargs"] == {
        "hints_main": ["a"],
        "hints_msg": ["b"],
        "hints_extra": ["c"],
        "hints2": ["d"],
        "q_title": "foo",
        "q_year": 2024,
        "force_mt": "tv",
        "season_hint_eff": 1,
        "episode_set": [1, 2],
        "cached_fp_tid": 7,
        "seed_candidates": [{"tmdb_id": 7}],
        "tmdb_factory": tmdb_lookup_flow.tmdb,
    }


def test_tmdb_lookup_flow_wrapper_uses_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/tmdb_lookup_flow.py")
    function_source = _get_function_source(
        "application/usecases/share_resolver/tmdb_lookup_flow.py",
        "build_candidate_sets_flow",
    )

    assert "from . import tmdb_lookup_parts" not in source
    assert 'import_module("application.usecases.share_resolver.tmdb_lookup_parts")' in source
    assert "return await _tmdb_lookup_parts_module().build_candidate_sets_flow(" in function_source


@pytest.mark.asyncio
async def test_tmdb_candidate_flow_build_candidate_sets_uses_shared_candidate_context_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import tmdb_candidate_flow
    from application.usecases.share_resolver.flow_types import CandidateBuildContext, build_tmdb_candidate_payload

    marker = CandidateBuildContext(q_title="共享上下文", used_mt="tv")
    context_payload = {"q_title": "共享 payload", "used_mt": "tv"}
    seen: dict[str, Any] = {}

    def _fake_build_candidate_build_context_payload(**kwargs: Any) -> dict[str, Any]:
        seen["builder_kwargs"] = kwargs
        return context_payload

    def _fake_candidate_build_context_from_payload(payload: dict[str, Any]) -> CandidateBuildContext:
        seen["payload"] = payload
        return marker

    async def _fake_build_candidate_sets_flow(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return {"cands_all": [{"tmdb_id": 1}]}

    monkeypatch.setattr(
        tmdb_candidate_flow,
        "build_candidate_build_context_payload",
        _fake_build_candidate_build_context_payload,
        raising=False,
    )
    monkeypatch.setattr(
        tmdb_candidate_flow,
        "candidate_build_context_from_payload",
        _fake_candidate_build_context_from_payload,
        raising=False,
    )

    class _LookupFlow:
        tmdb: Any = None

        @staticmethod
        async def build_candidate_sets_flow(**kwargs: Any) -> dict[str, Any]:
            return await _fake_build_candidate_sets_flow(**kwargs)

    monkeypatch.setattr(
        tmdb_candidate_flow,
        "CandidateBuildContext",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy context builder should not run")),
        raising=False,
    )

    import sys

    monkeypatch.setitem(sys.modules, "application.usecases.share_resolver.tmdb_lookup_flow", _LookupFlow)
    monkeypatch.setitem(
        sys.modules,
        "application.usecases.share_resolver.ports_access",
        type("_PortsAccessModule", (), {"tmdb": object()}),
    )
    from application.usecases import share_resolver as share_resolver_pkg

    monkeypatch.setattr(share_resolver_pkg, "tmdb_lookup_flow", _LookupFlow, raising=False)

    result = await tmdb_candidate_flow.build_candidate_sets(
        q_title="Dune",
        q_year=2024,
        force_mt="tv",
        season_hint_eff=2,
        seed_candidates=[{"tmdb_id": 1}],
    )

    assert seen["builder_kwargs"] == {
        "q_title": "Dune",
        "q_year": 2024,
        "force_mt": "tv",
        "season_hint_eff": 2,
    }
    assert seen["payload"] is context_payload
    assert seen["kwargs"] == {
        "q_title": "Dune",
        "q_year": 2024,
        "force_mt": "tv",
        "season_hint_eff": 2,
        "seed_candidates": [{"tmdb_id": 1}],
    }
    assert result == {
        **build_tmdb_candidate_payload(cands_all=[{"tmdb_id": 1}]),
        "_candidate_context": marker,
    }


def test_tmdb_candidate_flow_wrapper_uses_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/tmdb_candidate_flow.py")
    function_source = _get_function_source(
        "application/usecases/share_resolver/tmdb_candidate_flow.py",
        "build_candidate_sets",
    )

    assert "from . import tmdb_lookup_flow as lookup_flow" not in source
    assert 'import_module("application.usecases.share_resolver.tmdb_lookup_flow")' in source
    assert "from .tmdb_lookup import tmdb" not in source
    assert 'import_module("application.usecases.share_resolver.ports_access")' in source
    assert "_tmdb_lookup_flow_module()" in function_source
    assert 'lookup_flow.tmdb = kwargs.pop("tmdb_factory", None) or _ports_access_module().tmdb' in function_source


def test_flow_candidate_helpers_pre_resolve_branch_uses_shared_finalize_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "persist", "from_source": "shared"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    class _Biz:
        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared builder path should not warn")

    monkeypatch.setattr(
        flow_candidate_helpers,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    state = ResolveShareState(q_title="原始标题", force_mt="tv")
    result = flow_candidate_helpers._pre_resolve_branch(
        {
            "picked": {"tmdb_id": 42, "media_type": "movie", "title": "共享候选"},
            "from_source": "cache",
            "used_title": "共享标题",
            "used_year": 2024,
            "used_mt": "movie",
            "used_season": 2,
        },
        state,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "persist",
        "from_source": "cache",
        "used_title": "共享标题",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": 2,
        "cands_all": [{"tmdb_id": 42, "media_type": "movie", "title": "共享候选"}],
        "cands_show": [{"tmdb_id": 42, "media_type": "movie", "title": "共享候选"}],
        "picked": {"tmdb_id": 42, "media_type": "movie", "title": "共享候选"},
        "ok_pick": True,
        "auto_strength": "strong",
        "decision": "",
        "decision_code": "",
        "note": "✅ 分享识别流程结束（预检索命中分支）",
        "finish_tmdb_id": 42,
        "finish_media_type": "movie",
    }


def test_flow_candidate_helpers_locked_branch_payload_uses_shared_finalize_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "persist", "from_source": "shared-lock"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    state = ResolveShareState(
        q_title="原始标题",
        used_title="旧标题",
        used_year=2001,
        used_mt="tv",
        used_season=3,
        cands_all=[{"tmdb_id": 7}],
        cands_show=[{"tmdb_id": 7}],
    )

    result = flow_candidate_helpers._locked_branch_payload(
        state,
        {"tmdb_id": 77, "media_type": "movie", "title": "锁定标题", "year": 2024},
        77,
    )

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "persist",
        "from_source": "external_id_lock",
        "used_title": "锁定标题",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": 3,
        "cands_all": [{"tmdb_id": 7}],
        "cands_show": [{"tmdb_id": 7}],
        "picked": {"tmdb_id": 77, "media_type": "movie", "title": "锁定标题", "year": 2024},
        "ok_pick": True,
        "auto_strength": "strong",
        "decision": "",
        "decision_code": "",
        "note": "✅ 分享识别流程结束（外部 ID 锁定分支）",
        "finish_tmdb_id": 77,
        "finish_media_type": "movie",
    }


@pytest.mark.asyncio
async def test_flow_candidate_helpers_resolve_candidate_flow_uses_shared_finalize_builder_for_auto_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "persist", "from_source": "shared-auto"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    async def _fake_prepare_candidate_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_pre_resolve_func(**_kwargs: Any) -> dict[str, Any]:
        return {"cached_fp_tid": None}

    async def _fake_build_candidate_pack(
        state: Any,
        pre0: dict[str, Any],
        *,
        build_candidate_sets_func: Any,
        biz: Any,
    ) -> dict[str, Any]:
        del pre0, build_candidate_sets_func, biz
        state.cands_all = [{"tmdb_id": 42, "media_type": "tv"}]
        state.cands_show = [{"tmdb_id": 42, "media_type": "tv"}]
        state.used_title = "共享标题"
        state.used_year = 2024
        state.used_mt = "tv"
        state.used_season = 2
        return {}

    async def _fake_run_decision_stage(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "picked": {"tmdb_id": 42, "media_type": "tv"},
            "cands_all": [{"tmdb_id": 42, "media_type": "tv"}],
            "ok_pick": True,
            "auto_strength": "strong",
            "decision": "auto_bind",
            "decision_code": "AUTO_BIND_STRONG_EQ",
        }

    monkeypatch.setattr(flow_candidate_helpers, "_cache_hit_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_prepare_candidate_context", _fake_prepare_candidate_context, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_pre_resolve_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_build_candidate_pack", _fake_build_candidate_pack, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_external_lock_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_filter_tv_candidates", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_log_candidate_pack", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_run_decision_stage", _fake_run_decision_stage, raising=False)
    monkeypatch.setattr(
        flow_candidate_helpers,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(q_title="原始标题")

    result = await flow_candidate_helpers.resolve_candidate_flow(
        command,
        state,
        resolve_from_caches_initial_func=lambda **_kwargs: None,
        resolve_from_caches_with_sig_func=lambda **_kwargs: None,
        fetch_share_evidence_func=lambda **_kwargs: None,
        build_hint_pack_func=lambda **_kwargs: None,
        pre_resolve_func=_fake_pre_resolve_func,
        build_candidate_sets_func=lambda **_kwargs: None,
        decide_best_candidate_func=lambda **_kwargs: None,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=object(),
        logger=object(),
    )

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "persist",
        "from_source": "auto",
        "used_title": "共享标题",
        "used_year": 2024,
        "used_mt": "tv",
        "used_season": 2,
        "cands_all": [{"tmdb_id": 42, "media_type": "tv"}],
        "cands_show": [{"tmdb_id": 42, "media_type": "tv"}],
        "picked": {"tmdb_id": 42, "media_type": "tv"},
        "ok_pick": True,
        "auto_strength": "strong",
        "decision": "auto_bind",
        "decision_code": "AUTO_BIND_STRONG_EQ",
        "finish_tmdb_id": 42,
        "finish_media_type": "tv",
    }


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

    def _fake_finalize_branch_state_from_payload(payload: dict[str, Any]) -> FinalizeBranchState:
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
        branch_result={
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
        },
        finalize_func=_fake_finalize_func,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=_Biz(),
    )

    assert seen["payload"] == {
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


@pytest.mark.asyncio
async def test_flow_finalize_finalize_share_resolution_uses_shared_branch_state_parser_for_explicit_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_finalize
    from application.usecases.share_resolver.flow_types import FinalizeBranchState, ResolveShareCommand, ResolveShareState

    marker = FinalizeBranchState(
        kind="explicit",
        note="共享显式说明",
        from_source="shared-explicit",
        finish_tmdb_id=77,
        finish_media_type="movie",
        tmdb_id=77,
        media_type="movie",
    )
    seen: dict[str, Any] = {}

    def _fake_finalize_branch_state_from_payload(payload: dict[str, Any]) -> FinalizeBranchState:
        seen["payload"] = payload
        return marker

    def _fake_emit_finish(*_args: Any, **kwargs: Any) -> None:
        seen["emit_kwargs"] = kwargs

    class _Biz:
        def step(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    def _fake_upsert_mapping_func(**kwargs: Any) -> None:
        seen["upsert_kwargs"] = kwargs

    monkeypatch.setattr(
        flow_finalize,
        "finalize_branch_state_from_payload",
        _fake_finalize_branch_state_from_payload,
        raising=False,
    )
    monkeypatch.setattr(flow_finalize, "_emit_finish", _fake_emit_finish, raising=False)

    command = ResolveShareCommand(
        chat_id=1,
        user_id=2,
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        season_hint=3,
    )
    state = ResolveShareState(
        share_code="demo",
        receive_code="pw",
        share_code_hash="hash-demo",
        file_sig="sig-demo",
        best={"share_title": "显式分享"},
    )

    result = await flow_finalize.finalize_share_resolution(
        command,
        state,
        branch_result={
            "kind": "explicit",
            "tmdb_id": 9,
            "media_type": "tv",
            "from_source": "raw-explicit",
            "note": "raw-note",
            "finish_tmdb_id": 9,
            "finish_media_type": "tv",
        },
        finalize_func=lambda **_kwargs: (_ for _ in ()).throw(AssertionError("explicit branch should not call finalize_func")),
        upsert_mapping_func=_fake_upsert_mapping_func,
        biz=_Biz(),
    )

    assert seen["payload"] == {
        "kind": "explicit",
        "tmdb_id": 9,
        "media_type": "tv",
        "from_source": "raw-explicit",
        "note": "raw-note",
        "finish_tmdb_id": 9,
        "finish_media_type": "tv",
    }
    assert seen["upsert_kwargs"] == {
        "share_code": "demo",
        "receive_code": "pw",
        "tmdb_id": 77,
        "media_type": "movie",
        "title": "",
        "year": None,
        "season": 3,
        "strength": "strong",
        "confidence": 1.0,
        "evidence_title": "Dune",
        "evidence_year": None,
        "file_sig": "sig-demo",
    }
    assert seen["emit_kwargs"] == {
        "note": "共享显式说明",
        "biz": seen["emit_kwargs"]["biz"],
        "tmdb_id": 77,
        "media_type": "movie",
    }
    assert result == {
        "ok": True,
        "tmdb_id": 77,
        "share_code": "demo",
        "receive_code": "pw",
        "file_sig": "sig-demo",
        "share_title": "显式分享",
        "from": "shared-explicit",
        "media_type": "movie",
        "decision_trace": [],
    }


def test_candidate_merge_merge_and_score_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import candidate_merge, candidate_merge_parts

    seen: dict[str, Any] = {}
    marker = [{"tmdb_id": 1}]

    def _fake_impl(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(candidate_merge_parts, "merge_and_score", _fake_impl)

    result = candidate_merge.merge_and_score(
        gmap={"foo": {"results": []}},
        selected_hints=["foo"],
        hint_sources={"foo": "main"},
        seeds=[{"tmdb_id": 1}],
    )

    assert result is marker
    assert seen["args"] == ()
    assert seen["kwargs"] == {
        "gmap": {"foo": {"results": []}},
        "selected_hints": ["foo"],
        "hint_sources": {"foo": "main"},
        "seeds": [{"tmdb_id": 1}],
    }
