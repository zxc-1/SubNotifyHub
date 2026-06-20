from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from tests.helpers.share_resolver_builders import (
    build_autopick_context_payload,
    build_finalize_branch_payload_expectation,
)
from tests.unit.share_resolver_hotspots_pr16_support import _get_function_source, _read_source


def test_helper_source_does_not_import_deprecated_integration_facade() -> None:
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

    result = await integration_support.resolve_share_to_tmdb_optimized(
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


@pytest.mark.asyncio
async def test_tmdb_lookup_flow_wrapper_reads_parts_module_from_sys_modules_at_call_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    from types import ModuleType

    from application.usecases.share_resolver import tmdb_lookup_flow, tmdb_lookup_parts

    seen: dict[str, Any] = {}
    module_name = "application.usecases.share_resolver.tmdb_lookup_parts"
    marker_a = {"delegate": "A"}
    marker_b = {"delegate": "B"}

    assert sys.modules[module_name] is tmdb_lookup_parts

    async def _stale_impl(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("wrapper 使用了旧的 tmdb_lookup_parts 绑定，而不是调用时从 sys.modules 晚绑定")

    def _make_fake_module(tag: str, marker: dict[str, Any]) -> ModuleType:
        fake_module = ModuleType(module_name)

        async def _fake_impl(**kwargs: Any) -> dict[str, Any]:
            seen[f"kwargs_{tag}"] = kwargs
            return marker

        fake_module.build_candidate_sets_flow = _fake_impl  # type: ignore[attr-defined]
        return fake_module

    monkeypatch.setattr(tmdb_lookup_parts, "build_candidate_sets_flow", _stale_impl)
    monkeypatch.setitem(sys.modules, module_name, _make_fake_module("a", marker_a))

    result_a = await tmdb_lookup_flow.build_candidate_sets_flow(
        hints_main=["late-main"],
        hints_msg=["late-msg"],
        hints_extra=["late-extra"],
        hints2=["late-hints2"],
        q_title="late-title",
        q_year=2025,
        force_mt="movie",
        season_hint_eff=3,
        episode_set=[4, 5],
        cached_fp_tid=12,
        seed_candidates=[{"tmdb_id": 12}],
    )

    monkeypatch.setitem(sys.modules, module_name, _make_fake_module("b", marker_b))

    result_b = await tmdb_lookup_flow.build_candidate_sets_flow(
        hints_main=["late-main"],
        hints_msg=["late-msg"],
        hints_extra=["late-extra"],
        hints2=["late-hints2"],
        q_title="late-title",
        q_year=2025,
        force_mt="movie",
        season_hint_eff=3,
        episode_set=[4, 5],
        cached_fp_tid=12,
        seed_candidates=[{"tmdb_id": 12}],
    )

    expected_kwargs = {
        "hints_main": ["late-main"],
        "hints_msg": ["late-msg"],
        "hints_extra": ["late-extra"],
        "hints2": ["late-hints2"],
        "q_title": "late-title",
        "q_year": 2025,
        "force_mt": "movie",
        "season_hint_eff": 3,
        "episode_set": [4, 5],
        "cached_fp_tid": 12,
        "seed_candidates": [{"tmdb_id": 12}],
        "tmdb_factory": tmdb_lookup_flow.tmdb,
    }
    assert result_a is marker_a
    assert result_b is marker_b
    assert seen["kwargs_a"] == expected_kwargs
    assert seen["kwargs_b"] == expected_kwargs


@pytest.mark.asyncio
async def test_tmdb_candidate_flow_build_candidate_sets_uses_shared_candidate_context_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    from application.usecases.share_resolver import tmdb_candidate_flow
    from application.usecases.share_resolver.flow_types import CandidateBuildContext, build_tmdb_candidate_payload

    marker = CandidateBuildContext(q_title="共享上下文", used_mt="tv")
    context_payload = {"q_title": "共享 payload", "used_mt": "tv"}
    stale_tmdb = object()
    tmdb_marker = object()
    seen: dict[str, Any] = {}

    def _fake_build_candidate_build_context_payload(**kwargs: Any) -> dict[str, Any]:
        seen["builder_kwargs"] = kwargs
        return context_payload

    def _fake_candidate_build_context_from_payload(payload: dict[str, Any]) -> CandidateBuildContext:
        seen["payload"] = payload
        return marker

    async def _fake_build_candidate_sets_flow(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        seen["tmdb_seen_by_delegate"] = _LookupFlow.tmdb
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
        tmdb: Any = stale_tmdb

        @staticmethod
        async def build_candidate_sets_flow(**kwargs: Any) -> dict[str, Any]:
            return await _fake_build_candidate_sets_flow(**kwargs)

    monkeypatch.setattr(
        tmdb_candidate_flow,
        "CandidateBuildContext",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy context builder should not run")),
        raising=False,
    )

    monkeypatch.setitem(sys.modules, "application.usecases.share_resolver.tmdb_lookup_flow", _LookupFlow)
    monkeypatch.setitem(
        sys.modules,
        "application.usecases.share_resolver.ports_access",
        type("_PortsAccessModule", (), {"tmdb": tmdb_marker}),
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
    assert seen["tmdb_seen_by_delegate"] is tmdb_marker
    assert _LookupFlow.tmdb is tmdb_marker
    assert _LookupFlow.tmdb is not stale_tmdb
    assert result == {
        **build_tmdb_candidate_payload(cands_all=[{"tmdb_id": 1}]),
        "_candidate_context": marker,
    }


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
async def test_flow_candidate_helpers_passes_force_mt_to_pre_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    captured: dict[str, Any] = {}
    marker = {"kind": "persist", "from_source": "pre-resolve"}

    async def _fake_prepare_candidate_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_pre_resolve_func(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"picked": {"tmdb_id": 7, "media_type": "movie"}}

    monkeypatch.setattr(flow_candidate_helpers, "_cache_hit_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_prepare_candidate_context", _fake_prepare_candidate_context, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_pre_resolve_branch", lambda *args, **kwargs: marker, raising=False)

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(q_title="斗牛", q_year=2009, force_mt="movie")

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
    assert captured["force_mt"] == "movie"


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
