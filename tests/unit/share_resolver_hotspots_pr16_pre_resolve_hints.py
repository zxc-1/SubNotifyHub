from __future__ import annotations

import importlib
import re
from typing import Any

import pytest

from tests.unit.share_resolver_hotspots_pr16_support import _get_function_source, _read_source


def test_pr16_helper_modules_exist() -> None:
    pre_resolve_support = importlib.import_module("application.usecases.share_resolver.pre_resolve_support")
    flow_candidate_helpers = importlib.import_module("application.usecases.share_resolver.flow_candidate_helpers")
    hints_parts = importlib.import_module("application.usecases.share_resolver.hints.hints_parts")
    tmdb_lookup_parts = importlib.import_module("application.usecases.share_resolver.tmdb_lookup_parts")
    candidate_merge_parts = importlib.import_module("application.usecases.share_resolver.candidate_merge_parts")

    assert callable(getattr(pre_resolve_support, "extract_explicit_tmdb_id", None))
    assert callable(getattr(flow_candidate_helpers, "resolve_candidate_flow", None))
    assert callable(getattr(hints_parts, "_extract_message_state", None))
    assert callable(getattr(tmdb_lookup_parts, "build_candidate_sets_flow", None))
    assert callable(getattr(candidate_merge_parts, "merge_and_score", None))


def test_pre_resolve_extract_explicit_tmdb_id_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import pre_resolve, pre_resolve_support

    seen: dict[str, Any] = {}
    marker = (12345, True)

    def _fake_impl(*args: Any, **kwargs: Any) -> tuple[int, bool]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(pre_resolve_support, "extract_explicit_tmdb_id", _fake_impl)

    pattern = re.compile(r"tmdb:(\d+)")
    matcher = object()
    result = pre_resolve.extract_explicit_tmdb_id(["tmdb:12345"], pattern, matcher)

    assert result == marker
    assert seen["args"] == (["tmdb:12345"], pattern, matcher)
    assert seen["kwargs"] == {}


def test_pre_resolve_support_wrappers_use_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/pre_resolve.py")

    assert "from . import pre_resolve_support" not in source
    assert 'import_module("application.usecases.share_resolver.pre_resolve_support")' in source

    assert "return _pre_resolve_support_module().extract_explicit_tmdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "extract_explicit_tmdb_id",
    )
    assert "return _pre_resolve_support_module().extract_imdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "extract_imdb_id",
    )
    assert "return _pre_resolve_support_module().determine_media_type_preference(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "determine_media_type_preference",
    )
    assert "return _pre_resolve_support_module()._derive_title_year_from_evidence_without_tmdbid(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_derive_title_year_from_evidence_without_tmdbid",
    )
    assert "return await _pre_resolve_support_module()._validate_explicit_tmdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_validate_explicit_tmdb_id",
    )
    assert "return await _pre_resolve_support_module()._resolve_from_imdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_resolve_from_imdb_id",
    )
    assert "return _pre_resolve_support_module()._build_pre_resolve_sources(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_build_pre_resolve_sources",
    )
    assert "return _pre_resolve_support_module()._has_strong_tv_evidence(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_has_strong_tv_evidence",
    )
    assert "return _pre_resolve_support_module()._has_tvish_evidence(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_has_tvish_evidence",
    )
    assert "return _pre_resolve_support_module()._recover_explicit_query_title(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_recover_explicit_query_title",
    )
    assert "return await _pre_resolve_support_module()._maybe_seed_explicit_tmdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_maybe_seed_explicit_tmdb_id",
    )
    assert "return await _pre_resolve_support_module()._maybe_seed_imdb_id(" in _get_function_source(
        "application/usecases/share_resolver/pre_resolve.py",
        "_maybe_seed_imdb_id",
    )


def test_pre_resolve_support_stays_helper_owner_without_main_entry() -> None:
    source = _read_source("application/usecases/share_resolver/pre_resolve_support.py")

    assert "def pre_resolve_from_names_and_caches(" not in source
    assert "async def _resolve_from_title_cache(" not in source
    assert "async def _resolve_from_weak_cache(" not in source
    assert "async def _resolve_from_series_cache(" not in source


def test_pre_resolve_warn_helpers_keep_owner_boundaries() -> None:
    pre_resolve_source = _read_source("application/usecases/share_resolver/pre_resolve.py")
    pre_resolve_support_source = _read_source("application/usecases/share_resolver/pre_resolve_support.py")
    hints_support_source = _read_source("application/usecases/share_resolver/hints/hints_support.py")

    assert "def _warn_pre_resolve(" in pre_resolve_source
    assert "def _warn_pre_resolve_support(" in pre_resolve_support_source
    assert "def _warn_hints_support(" in hints_support_source
    assert pre_resolve_source.count("logger.warn_once(") == 1
    assert pre_resolve_support_source.count("logger.warn_once(") == 1
    assert hints_support_source.count("logger.warn_once(") == 1


def test_candidate_merge_wrappers_use_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/candidate_merge.py")

    assert "from . import candidate_merge_parts" not in source
    assert 'import_module("application.usecases.share_resolver.candidate_merge_parts")' in source

    assert "return _candidate_merge_parts_module().merge_candidates(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "merge_candidates",
    )
    assert "return _candidate_merge_parts_module().inject_seeds(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "inject_seeds",
    )
    assert "return _candidate_merge_parts_module().compute_top1_consensus(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "compute_top1_consensus",
    )
    assert "return _candidate_merge_parts_module().attach_top1_support(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "attach_top1_support",
    )
    assert "return _candidate_merge_parts_module().apply_evidence_fusion(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_evidence_fusion",
    )
    assert "return _candidate_merge_parts_module().build_candidate_list(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "build_candidate_list",
    )
    assert "return _candidate_merge_parts_module().merge_and_score(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "merge_and_score",
    )
    assert "return _candidate_merge_parts_module().apply_year_affinity_bias(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_year_affinity_bias",
    )
    assert "return _candidate_merge_parts_module().apply_title_cache_bias(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_title_cache_bias",
    )
    assert "return _candidate_merge_parts_module().apply_sequel_penalty(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_sequel_penalty",
    )
    assert "return _candidate_merge_parts_module().sort_by_fused_score(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "sort_by_fused_score",
    )
    assert "return _candidate_merge_parts_module().apply_anime_bonus(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_anime_bonus",
    )
    assert "return await _candidate_merge_parts_module().apply_alias_bonus(" in _get_function_source(
        "application/usecases/share_resolver/candidate_merge.py",
        "apply_alias_bonus",
    )


@pytest.mark.asyncio
async def test_flow_candidates_resolve_candidate_flow_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers, flow_candidates

    seen: dict[str, Any] = {}
    marker = {"kind": "return", "out": {"ok": False}}

    async def _fake_impl(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(flow_candidate_helpers, "resolve_candidate_flow", _fake_impl)

    result = await flow_candidates.resolve_candidate_flow(
        "command",
        "state",
        resolve_from_caches_initial_func="initial",
        resolve_from_caches_with_sig_func="sig",
        fetch_share_evidence_func="evidence",
        build_hint_pack_func="hint_pack",
        pre_resolve_func="pre_resolve",
        build_candidate_sets_func="build_candidates",
        decide_best_candidate_func="decide",
        upsert_mapping_func="upsert",
        biz="biz",
        logger="logger",
    )

    assert result is marker
    assert seen["args"] == ("command", "state")
    assert seen["kwargs"] == {
        "resolve_from_caches_initial_func": "initial",
        "resolve_from_caches_with_sig_func": "sig",
        "fetch_share_evidence_func": "evidence",
        "build_hint_pack_func": "hint_pack",
        "pre_resolve_func": "pre_resolve",
        "build_candidate_sets_func": "build_candidates",
        "decide_best_candidate_func": "decide",
        "upsert_mapping_func": "upsert",
        "biz": "biz",
        "logger": "logger",
    }


def test_flow_candidates_wrapper_uses_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/flow_candidates.py")
    function_source = _get_function_source(
        "application/usecases/share_resolver/flow_candidates.py",
        "resolve_candidate_flow",
    )

    assert "from . import flow_candidate_helpers" not in source
    assert 'import_module("application.usecases.share_resolver.flow_candidate_helpers")' in source
    assert "return await _flow_candidate_helpers_module().resolve_candidate_flow(command, state, **kwargs)" in function_source


def test_flow_candidate_helpers_cache_hit_branch_uses_shared_finalize_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "return", "from_source": "shared-return"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    class _Biz:
        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared return builder path should not warn")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(share_code="demo", receive_code="pw", share_code_hash="hash-demo", decision_trace=["start"])

    result = flow_candidate_helpers._cache_hit_branch(
        command,
        state,
        resolve_from_caches_initial_func=lambda **_kwargs: {"ok": True, "tmdb_id": 42, "media_type": "movie"},
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "return",
        "out": {"ok": True, "tmdb_id": 42, "media_type": "movie"},
        "note": "✅ 分享识别流程结束（缓存命中分支）",
    }


def test_flow_candidate_helpers_missing_hints_branch_uses_shared_finalize_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "return", "from_source": "shared-missing"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    state = ResolveShareState(share_code="demo", decision_trace=["start"])

    result = flow_candidate_helpers._missing_hints_branch(state)

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "return",
        "out": {"ok": False, "reason": "no_hints", "share_code": "demo", "decision_trace": ["start"]},
        "note": "ℹ️ 分享识别流程结束：无可用线索（无法匹配）",
    }


@pytest.mark.asyncio
async def test_flow_prepare_prepare_share_resolution_uses_shared_finalize_builder_for_empty_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_prepare
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    seen: dict[str, Any] = {}
    marker = {"kind": "return", "from_source": "shared-empty"}

    def _fake_build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        flow_prepare,
        "build_finalize_branch_payload",
        _fake_build_finalize_branch_payload,
        raising=False,
    )

    class _Biz:
        def step(self, *_args: Any, **kwargs: Any) -> None:
            seen.setdefault("steps", []).append(kwargs)

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared empty-url builder path should not warn")

    class _Share115:
        def parse_share_url(self, _url: str) -> tuple[str, str]:
            raise AssertionError("empty-url branch should not parse share url")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="   ")
    state = ResolveShareState()

    result = await flow_prepare.prepare_share_resolution(
        command,
        state,
        init_db_func=lambda: None,
        cleanup_pending_func=lambda *_args, **_kwargs: None,
        get_mapping_func=lambda *_args, **_kwargs: None,
        share115_factory=lambda: _Share115(),
        tmdb_factory=lambda: None,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result is marker
    assert seen["kwargs"] == {
        "kind": "return",
        "out": {"ok": False, "reason": "empty_url", "decision_trace": ["start"]},
        "note": "ℹ️ 分享识别流程结束：输入为空（无法识别）",
    }


def test_hints_core_extract_message_state_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver.hints import hints_core, hints_support

    seen: dict[str, Any] = {}
    marker = {"hints_main": ["Delegated"]}

    def _fake_impl(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen["args"] = args
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(hints_support, "_extract_message_state", _fake_impl)

    result = hints_core._extract_message_state(
        share_url="https://example.com/s/abc",
        hint_text="test",
        hint_text_raw="raw",
    )

    assert result is marker
    assert seen["args"] == ()
    assert seen["kwargs"] == {
        "share_url": "https://example.com/s/abc",
        "hint_text": "test",
        "hint_text_raw": "raw",
    }


def test_hints_core_wrappers_use_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/hints/hints_core.py")

    assert "from . import hints_support" not in source
    assert "from .. import hints_pack_flow" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' in source

    assert "return _hints_support_module()._get_tmdb_matcher(tmdb_factory=tmdb)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_get_tmdb_matcher",
    )
    assert "return _hints_support_module()._extract_message_state(" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_extract_message_state",
    )
    assert "return _hints_support_module()._collect_best_evidence(" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_collect_best_evidence",
    )
    assert "return _hints_support_module()._resolve_query_title_year(**kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_resolve_query_title_year",
    )
    assert "return _hints_support_module()._collect_evidence_texts(items)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_collect_evidence_texts",
    )
    assert "return _hints_support_module()._derive_episode_metrics(**kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_derive_episode_metrics",
    )
    assert "return _hints_support_module()._determine_force_media_type(**kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_determine_force_media_type",
    )
    assert "return _hints_support_module()._compute_evidence_level(**kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_compute_evidence_level",
    )
    assert "return _hints_support_module()._maybe_promote_single_video_evidence(**kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_maybe_promote_single_video_evidence",
    )
    assert "return _hints_support_module()._extract_subtitle_group_info(evidence_texts)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_extract_subtitle_group_info",
    )
    assert "return _hints_support_module()._build_hint_pack_impl(tmdb_factory=tmdb, **kwargs)" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "_build_hint_pack_impl",
    )
    assert "return _hints_pack_flow_module().build_hint_pack(" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_core.py",
        "build_hint_pack",
    )


def test_hints_parts_wrappers_use_runtime_module_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/hints/hints_parts.py")

    assert "from . import hints_support" not in source
    assert "from .. import hints_pack_flow" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_core")' in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' not in source

    hints_parts_get_tmdb_matcher_source = _get_function_source(
        "application/usecases/share_resolver/hints/hints_parts.py",
        "_get_tmdb_matcher",
    )
    assert "return _hints_support_module()._get_tmdb_matcher(tmdb_factory=tmdb)" in hints_parts_get_tmdb_matcher_source
    assert "return _hints_core_module()._extract_message_state(" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_parts.py",
        "_extract_message_state",
    )
    assert "return _hints_core_module().build_hint_pack(" in _get_function_source(
        "application/usecases/share_resolver/hints/hints_parts.py",
        "build_hint_pack",
    )
