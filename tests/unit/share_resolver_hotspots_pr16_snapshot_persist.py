from __future__ import annotations

from typing import Any

import pytest

from tests.unit.share_resolver_hotspots_pr16_support import _get_function_source, _read_source


def test_hints_support_stays_helper_owner_without_facade_entry() -> None:
    source = _read_source("application/usecases/share_resolver/hints/hints_support.py")

    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' not in source
    assert "def build_hint_pack(" not in source
    assert "def _build_hint_pack_impl(" in source


def test_hints_pack_flow_uses_runtime_direct_hints_core_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/hints_pack_flow.py")
    function_source = _get_function_source(
        "application/usecases/share_resolver/hints_pack_flow.py",
        "_build_hint_pack_payload",
    )

    assert "from .hints import hints_core as _hints_core" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_core")' in source
    assert "_SHARED_HINT_PACK_BUILDER or vars(_hints_core_module())" in function_source
    assert '"build_hint_pack_payload"' in function_source
    assert "_build_hint_pack_impl" not in function_source


def test_integration_wrappers_use_runtime_support_delegate() -> None:
    source = _read_source("application/usecases/share_resolver/integration.py")

    assert 'import_module("application.usecases.share_resolver.integration_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_detection")' not in source
    assert "return _integration_support_module().detect_multi_season_markers(" in _get_function_source(
        "application/usecases/share_resolver/integration.py",
        "detect_multi_season_markers",
    )
    assert "return _integration_support_module().detect_mixed_content(" in _get_function_source(
        "application/usecases/share_resolver/integration.py",
        "detect_mixed_content",
    )
    assert "return _integration_support_module().detect_part_markers(" in _get_function_source(
        "application/usecases/share_resolver/integration.py",
        "detect_part_markers",
    )
    assert "return await _integration_support_module().resolve_share_to_tmdb_optimized(" in _get_function_source(
        "application/usecases/share_resolver/integration.py",
        "resolve_share_to_tmdb_optimized",
    )


def test_hints_pack_flow_build_hint_pack_payload_delegates_to_shared_impl(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import hints_pack_flow

    seen: dict[str, Any] = {}
    marker = {"clean_title": "共享实现", "q_title": "Dune", "q_year": 2024}

    def _fake_impl(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(hints_pack_flow, "_SHARED_HINT_PACK_BUILDER", _fake_impl, raising=False)
    monkeypatch.setattr(
        hints_pack_flow,
        "_get_tmdb_matcher",
        lambda: (_ for _ in ()).throw(AssertionError("legacy payload builder should not run")),
        raising=False,
    )

    result = hints_pack_flow._build_hint_pack_payload(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="Dune",
        season_hint=1,
        best={"ok": True},
        evidence_temp_unavailable=True,
        evidence_weak=False,
    )

    assert result is marker
    assert seen["kwargs"] == {
        "share_url": "https://115.com/s/demo",
        "hint_text": "Dune",
        "hint_text_raw": "Dune",
        "season_hint": 1,
        "best": {"ok": True},
        "evidence_temp_unavailable": True,
        "evidence_weak": False,
    }


def test_hints_pack_flow_build_hint_pack_uses_shared_result_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import hints_pack_flow

    seen: dict[str, Any] = {}
    raw_payload = {"clean_title": "raw-title", "season_infer": 2}
    marker = {"clean_title": "shared-title", "season_infer": 2}

    def _fake_build_hint_pack_result_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        hints_pack_flow,
        "_build_hint_pack_payload",
        lambda **_kwargs: raw_payload,
        raising=False,
    )
    monkeypatch.setattr(
        hints_pack_flow,
        "build_hint_pack_result_payload",
        _fake_build_hint_pack_result_payload,
        raising=False,
    )
    monkeypatch.setattr(
        hints_pack_flow,
        "_state_from_payload",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy merged path should not run")),
        raising=False,
    )

    result = hints_pack_flow.build_hint_pack(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="Dune",
        season_hint=1,
        best={"ok": True},
    )

    assert result == marker
    assert seen["kwargs"] == raw_payload


def test_flow_candidate_helpers_apply_hint_pack_uses_shared_state_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import HintPackState, ResolveShareCommand, ResolveShareState

    marker = HintPackState(
        hints_main=["main"],
        hints_msg=["msg"],
        hints_extra=["extra"],
        hints2=["hint"],
        q_title="斗牛",
        q_year=2009,
        tvish=True,
        season_hint_eff=1,
        force_mt="movie",
        clean_title="共享状态",
        clean_year=2009,
        clean_conf=0.88,
        clean_media_hint="movie",
        standard_rate=0.75,
        episode_set=[1, 2],
        episode_best_files=[{"episode": 1, "name": "demo.mkv", "size": 1}],
        episode_dup_count=2,
        count_mismatch=True,
        share_title="分享标题",
        filename="demo.mkv",
        hint_name="hint-name",
        dir_path=["dir-a"],
        video_samples=["demo.mkv"],
        video_count=12,
        vc_reliable=True,
        evidence_level=3,
        evidence_level_desc="L3:multi_video_samples",
    )
    seen: dict[str, Any] = {}

    def _fake_hint_pack_state_from_payload(payload: dict[str, Any]) -> HintPackState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "hint_pack_state_from_payload",
        _fake_hint_pack_state_from_payload,
        raising=False,
    )

    def _fake_build_hint_pack(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return {
            "season_infer": 1,
            "season_level": "strong",
            "season_source": "raw",
            "evidence_temp_unavailable": True,
            "evidence_weak": True,
            "standard_rate": object(),
            "episode_dup_count": object(),
            "video_count": object(),
            "evidence_level": object(),
        }

    class _Biz:
        def step(self, *_args: Any, **kwargs: Any) -> None:
            seen["biz_step"] = kwargs

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("raw payload coercion should not run")

    state = ResolveShareState(share_code_hash="hash-demo")
    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo", hint_text="Dune", season_hint=1)

    flow_candidate_helpers._apply_hint_pack(
        command,
        state,
        build_hint_pack_func=_fake_build_hint_pack,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert seen["kwargs"]["share_url"] == "https://115.com/s/demo"
    assert state.clean_title == "共享状态"
    assert state.clean_conf == 0.88
    assert state.standard_rate == 0.75
    assert state.episode_dup_count == 2
    assert state.video_count == 12
    assert state.evidence_level == 3
    assert state.evidence_level_desc == "L3:multi_video_samples"
    assert seen["biz_step"]["清洗置信度"] == 0.88
    assert seen["biz_step"]["视频数"] == 12


def test_snapshot_scan_flow_state_from_payload_uses_shared_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import snapshot_scan_flow
    from application.usecases.share_resolver.flow_types import ShareEvidenceState

    marker = ShareEvidenceState(
        best={"share_title": "共享证据"},
        share_title="共享证据",
        filename="demo.mkv",
        hint_name="hint-demo",
        dir_path=["dir-a"],
        video_samples=["demo.mkv"],
        video_file_names=["demo.mkv"],
        video_files=[{"name": "demo.mkv"}],
        video_count=3,
        vc_reliable=True,
        file_sig="sig-demo",
        fallback=True,
        reason="shared",
        reason_code="from-helper",
        error={"detail": "x"},
    )
    seen: dict[str, Any] = {}

    def _fake_share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        snapshot_scan_flow,
        "share_evidence_state_from_payload",
        _fake_share_evidence_state_from_payload,
        raising=False,
    )

    payload = {
        "best": {
            "share_title": "原始标题",
            "filename": "raw.mkv",
            "video_count": object(),
        },
        "file_sig": "raw-sig",
        "reason": "raw-reason",
        "reason_code": "raw-code",
    }

    result = snapshot_scan_flow._state_from_payload(payload)

    assert result is marker
    assert seen["payload"] is payload


@pytest.mark.asyncio
async def test_snapshot_scan_flow_fetch_share_evidence_uses_shared_result_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import snapshot_scan_flow

    seen: dict[str, Any] = {}
    raw_payload = {"ok": True, "file_sig": "raw-sig", "scan_strategy": "deep1"}
    marker = {"ok": True, "file_sig": "shared-sig", "scan_strategy": "deep1"}

    async def _fake_fetch_share_evidence_payload(**_kwargs: Any) -> dict[str, Any]:
        return raw_payload

    def _fake_build_share_evidence_result_payload(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(
        snapshot_scan_flow,
        "_fetch_share_evidence_payload",
        _fake_fetch_share_evidence_payload,
        raising=False,
    )
    monkeypatch.setattr(
        snapshot_scan_flow,
        "build_share_evidence_result_payload",
        _fake_build_share_evidence_result_payload,
        raising=False,
    )
    monkeypatch.setattr(
        snapshot_scan_flow,
        "_state_from_payload",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy merged path should not run")),
        raising=False,
    )

    result = await snapshot_scan_flow.fetch_share_evidence(
        share_url="https://115.com/s/demo",
        share_code="demo",
        receive_code="",
    )

    assert result == marker
    assert seen["kwargs"] == raw_payload


@pytest.mark.asyncio
async def test_flow_candidate_helpers_collect_share_evidence_uses_shared_parser_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState, ShareEvidenceState

    marker = ShareEvidenceState(
        ok=True,
        best={"share_title": "共享证据"},
        share_title="共享证据",
        file_sig="sig-from-helper",
        evidence_weak=True,
    )
    seen: dict[str, Any] = {}

    def _fake_share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "share_evidence_state_from_payload",
        _fake_share_evidence_state_from_payload,
        raising=False,
    )

    async def _fake_fetch_share_evidence(**_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "best": {"share_title": "原始标题"},
            "file_sig": "raw-sig",
            "evidence_weak": False,
        }

    class _Biz:
        def step(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def warn(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared parser path should not warn")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(share_code="demo", share_code_hash="hash-demo")

    await flow_candidate_helpers._collect_share_evidence(
        command,
        state,
        fetch_share_evidence_func=_fake_fetch_share_evidence,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert seen["payload"] == {
        "ok": True,
        "best": {"share_title": "原始标题"},
        "file_sig": "raw-sig",
        "evidence_weak": False,
    }
    assert state.best == {"share_title": "共享证据"}
    assert state.file_sig == "sig-from-helper"
    assert state.evidence_weak is True


@pytest.mark.asyncio
async def test_flow_candidate_helpers_collect_share_evidence_uses_shared_parser_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState, ShareEvidenceState

    marker = ShareEvidenceState(
        ok=False,
        temp_unavailable=True,
        reason="shared-reason",
        reason_code="shared-code",
        error={"detail": "shared"},
    )
    seen: dict[str, Any] = {}

    def _fake_share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_candidate_helpers,
        "share_evidence_state_from_payload",
        _fake_share_evidence_state_from_payload,
        raising=False,
    )

    async def _fake_fetch_share_evidence(**_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "temp_unavailable": False,
            "reason": "raw-reason",
            "reason_code": "raw-code",
            "error": {"detail": "raw"},
        }

    class _Biz:
        def step(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def warn(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared parser path should not warn")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(share_code="demo", share_code_hash="hash-demo")

    await flow_candidate_helpers._collect_share_evidence(
        command,
        state,
        fetch_share_evidence_func=_fake_fetch_share_evidence,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert seen["payload"] == {
        "ok": False,
        "temp_unavailable": False,
        "reason": "raw-reason",
        "reason_code": "raw-code",
        "error": {"detail": "raw"},
    }
    assert state.evidence_temp_unavailable is True
    assert state.evidence_reason == "shared-reason"
    assert state.evidence_reason_code == "shared-code"
    assert state.evidence_error == {"detail": "shared"}


@pytest.mark.asyncio
async def test_flow_candidate_helpers_collect_share_evidence_marks_fetch_exception_as_upstream_failure() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState

    async def _fail_fetch_share_evidence(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("share fetch boom")

    class _Biz:
        def step(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def warn(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    state = ResolveShareState(share_code="demo", share_code_hash="hash-demo")

    await flow_candidate_helpers._collect_share_evidence(
        command,
        state,
        fetch_share_evidence_func=_fail_fetch_share_evidence,
        biz=_Biz(),
        logger=_Logger(),
    )
    result = flow_candidate_helpers._missing_hints_branch(state)

    assert result is not None
    assert result["out"]["reason"] == "share115_fetch_failed"
    assert result["out"]["evidence_error"] == {"error": "RuntimeError", "message": "share fetch boom"}


@pytest.mark.asyncio
async def test_flow_explicit_resolve_explicit_flow_uses_shared_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_explicit
    from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState, ShareEvidenceState

    marker = ShareEvidenceState(
        ok=True,
        best={"share_title": "共享显式证据"},
        share_title="共享显式证据",
        file_sig="explicit-helper-sig",
    )
    seen: dict[str, Any] = {}

    def _fake_share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_explicit,
        "share_evidence_state_from_payload",
        _fake_share_evidence_state_from_payload,
        raising=False,
    )

    async def _fake_tmdb_detail_safe(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"media_type": "movie"}

    async def _fake_fetch_share_evidence(**_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "best": {"share_title": "原始显式证据"},
            "file_sig": "raw-explicit-sig",
        }

    class _Biz:
        def ok(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class _Logger:
        def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("shared parser path should not warn")

    command = ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo", explicit_tmdb_id=123)
    state = ResolveShareState(share_code="demo", share_code_hash="hash-demo")

    result = await flow_explicit.resolve_explicit_flow(
        command,
        state,
        tmdb_detail_safe_func=_fake_tmdb_detail_safe,
        fetch_share_evidence_func=_fake_fetch_share_evidence,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result["tmdb_id"] == 123
    assert seen["payload"] == {
        "ok": True,
        "best": {"share_title": "原始显式证据"},
        "file_sig": "raw-explicit-sig",
    }
    assert state.best == {"share_title": "共享显式证据"}
    assert state.file_sig == "explicit-helper-sig"
