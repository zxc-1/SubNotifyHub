from __future__ import annotations

from typing import Any

import pytest

from core.stage_timer import StageTimer


def test_resolve_share_command_keeps_public_inputs() -> None:
    from application.usecases.share_resolver.flow_types import ResolveShareCommand

    cmd = ResolveShareCommand(
        chat_id=123,
        user_id=456,
        share_url="https://115cdn.com/s/abcd?password=efgh",
        hint_text="斗牛 (2009)",
        hint_text_raw="斗牛 (2009)\n频道：@Lsp115",
        season_hint=2,
        explicit_tmdb_id=558582,
    )

    assert cmd.chat_id == 123
    assert cmd.user_id == 456
    assert cmd.share_url.endswith("password=efgh")
    assert cmd.hint_text == "斗牛 (2009)"
    assert "\n" in str(cmd.hint_text_raw)
    assert cmd.season_hint == 2
    assert cmd.explicit_tmdb_id == 558582


def test_resolve_share_state_starts_with_isolated_mutable_defaults() -> None:
    from application.usecases.share_resolver.flow_types import ResolveShareState

    left = ResolveShareState(trace_id="trace-left")
    right = ResolveShareState(trace_id="trace-right")

    left.decision_trace.append("start")
    left.best["share_title"] = "Cow"

    assert left.trace_id == "trace-left"
    assert right.trace_id == "trace-right"
    assert left.decision_trace == ["start"]
    assert right.decision_trace == []
    assert left.best == {"share_title": "Cow"}
    assert right.best == {}
    assert isinstance(left.timer, StageTimer)
    assert isinstance(right.timer, StageTimer)


def test_share_resolver_exact_name_modules_and_types_are_importable() -> None:
    from application.usecases.share_resolver import (
        decision_rules,
        hints_pack_flow,
        persist_finalize_flow,
        snapshot_scan_flow,
        tmdb_candidate_flow,
    )
    from application.usecases.share_resolver.flow_types import (
        CandidateBuildContext,
        CandidateDecisionState,
        HintPackState,
        ShareEvidenceState,
    )

    assert hints_pack_flow is not None
    assert snapshot_scan_flow is not None
    assert tmdb_candidate_flow is not None
    assert decision_rules is not None
    assert persist_finalize_flow is not None
    assert HintPackState(clean_title="demo").clean_title == "demo"
    assert ShareEvidenceState(reason="weak").reason == "weak"
    assert CandidateBuildContext(q_title="demo").q_title == "demo"
    assert CandidateDecisionState(decision="auto_bind").decision == "auto_bind"


def test_share_evidence_state_from_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import share_evidence_state_from_payload

    payload = {
        "best": {
            "share_title": "共享标题",
            "filename": "demo.mkv",
            "hint_name": "hint-demo",
            "dir_path": ["dir-a"],
            "video_samples": ["sample.mkv"],
            "video_file_names": ["demo.mkv"],
            "video_files": [{"name": "demo.mkv"}],
            "video_count": object(),
            "vc_reliable": 1,
            "fallback": 1,
        },
        "file_sig": "sig-demo",
        "reason": None,
        "reason_code": "weak",
        "error": {"detail": "x"},
    }

    state = share_evidence_state_from_payload(payload)

    assert state.best == payload["best"]
    assert state.share_title == "共享标题"
    assert state.filename == "demo.mkv"
    assert state.hint_name == "hint-demo"
    assert state.dir_path == ["dir-a"]
    assert state.video_samples == ["sample.mkv"]
    assert state.video_file_names == ["demo.mkv"]
    assert state.video_files == [{"name": "demo.mkv"}]
    assert state.video_count == 0
    assert state.vc_reliable is True
    assert state.ok is False
    assert state.temp_unavailable is False
    assert state.evidence_weak is False
    assert state.file_sig == "sig-demo"
    assert state.fallback is True
    assert state.reason == ""
    assert state.reason_code == "weak"
    assert state.error == {"detail": "x"}


def test_candidate_decision_state_from_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import candidate_decision_state_from_payload

    payload = {
        "ok_pick": 1,
        "picked": {"tmdb_id": 42},
        "auto_strength": None,
        "decision": None,
        "decision_code": "AUTO_BIND_STRONG_EQ",
        "cands_all": [{"tmdb_id": 42}],
        "auto_score": object(),
        "auto_cov": "0.55",
        "auto_gap": None,
        "gated": 1,
        "evidence_level": object(),
        "evidence_level_desc": None,
    }

    state = candidate_decision_state_from_payload(payload)

    assert state.ok_pick is True
    assert state.picked == {"tmdb_id": 42}
    assert state.auto_strength == ""
    assert state.decision == ""
    assert state.decision_code == "AUTO_BIND_STRONG_EQ"
    assert state.cands_all == [{"tmdb_id": 42}]
    assert state.auto_score == 0.0
    assert state.auto_cov == 0.55
    assert state.auto_gap == 0.0
    assert state.gated is True
    assert state.evidence_level == 0
    assert state.evidence_level_desc == ""
    assert state.strong_eq is True
    assert state.weak_single_auto_sub is False


def test_build_candidate_decision_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import build_candidate_decision_payload

    payload = build_candidate_decision_payload(
        ok_pick=1,
        picked=[],
        auto_strength=None,
        decision=None,
        decision_code="AUTO_SUBSCRIBE_WEAK_SINGLE",
        cands_all=({"tmdb_id": 42},),
        auto_score=object(),
        auto_cov="0.55",
        auto_gap=None,
        gated=1,
        evidence_level=object(),
        evidence_level_desc=None,
    )

    assert payload == {
        "ok_pick": True,
        "picked": None,
        "auto_strength": "",
        "decision": "",
        "decision_code": "AUTO_SUBSCRIBE_WEAK_SINGLE",
        "cands_all": [{"tmdb_id": 42}],
        "auto_score": 0.0,
        "auto_cov": 0.55,
        "auto_gap": 0.0,
        "gated": True,
        "evidence_level": 0,
        "evidence_level_desc": "",
    }


def test_build_candidate_decision_payload_uses_shared_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_types
    from application.usecases.share_resolver.flow_types import CandidateDecisionState

    marker = CandidateDecisionState(
        ok_pick=True,
        picked={"tmdb_id": 99},
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO_BIND_STRONG_EQ",
        cands_all=[{"tmdb_id": 99}],
        auto_score=0.88,
        auto_cov=0.77,
        auto_gap=0.11,
        gated=False,
        evidence_level=3,
        evidence_level_desc="L3",
        strong_eq=True,
        weak_single_auto_sub=False,
    )
    seen: dict[str, Any] = {}

    def _fake_candidate_decision_state_from_payload(payload: dict[str, Any]) -> CandidateDecisionState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_types,
        "candidate_decision_state_from_payload",
        _fake_candidate_decision_state_from_payload,
        raising=False,
    )

    result = flow_types.build_candidate_decision_payload(ok_pick=False, decision_code="raw")

    assert seen["payload"] == {"ok_pick": False, "decision_code": "raw"}
    assert result == {
        "ok_pick": True,
        "picked": {"tmdb_id": 99},
        "auto_strength": "strong",
        "decision": "auto_bind",
        "decision_code": "AUTO_BIND_STRONG_EQ",
        "cands_all": [{"tmdb_id": 99}],
        "auto_score": 0.88,
        "auto_cov": 0.77,
        "auto_gap": 0.11,
        "gated": False,
        "evidence_level": 3,
        "evidence_level_desc": "L3",
    }


def test_build_hint_pack_result_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import build_hint_pack_result_payload

    payload = build_hint_pack_result_payload(
        clean_title=None,
        q_title=None,
        q_year=2024,
        selected_hints=("a", "b"),
        has_main_hint=1,
        season_infer=3,
    )

    assert payload == {
        "clean_title": "",
        "q_title": "",
        "q_year": 2024,
        "selected_hints": ["a", "b"],
        "has_main_hint": True,
        "season_infer": 3,
    }


def test_build_hint_pack_result_payload_uses_shared_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_types
    from application.usecases.share_resolver.flow_types import HintPackState

    marker = HintPackState(
        clean_title="共享清洗标题",
        q_title="共享查询标题",
        q_year=2025,
        selected_hints=["主提示"],
        has_main_hint=True,
    )
    seen: dict[str, Any] = {}

    def _fake_hint_pack_state_from_payload(payload: dict[str, Any]) -> HintPackState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_types,
        "hint_pack_state_from_payload",
        _fake_hint_pack_state_from_payload,
        raising=False,
    )

    result = flow_types.build_hint_pack_result_payload(clean_title="raw", season_source="raw-source")

    assert seen["payload"] == {"clean_title": "raw", "season_source": "raw-source"}
    assert result == {
        "clean_title": "共享清洗标题",
        "season_source": "raw-source",
        "q_title": "共享查询标题",
        "q_year": 2025,
        "selected_hints": ["主提示"],
        "has_main_hint": True,
    }


def test_hint_pack_state_from_payload_drops_scalar_collection_fields() -> None:
    from application.usecases.share_resolver.flow_types import hint_pack_state_from_payload

    state = hint_pack_state_from_payload(
        {
            "hints_main": "Dune",
            "hints_msg": {"title": "Dune"},
            "hints_extra": "extra",
            "hints2": "Dune",
            "episode_set": "12",
            "episode_best_files": {"name": "Dune.mkv"},
            "dir_path": "Movies/Dune",
            "video_samples": "Dune.mkv",
            "selected_hints": "Dune",
        }
    )

    assert state.hints_main == []
    assert state.hints_msg == []
    assert state.hints_extra == []
    assert state.hints2 == []
    assert state.episode_set == []
    assert state.episode_best_files == []
    assert state.dir_path == []
    assert state.video_samples == []
    assert state.selected_hints == []


def test_build_share_evidence_result_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import build_share_evidence_result_payload

    payload = build_share_evidence_result_payload(
        file_sig=None,
        reason=None,
        reason_code=None,
        scan_strategy="fast_strong",
    )

    assert payload == {
        "file_sig": "",
        "reason": "",
        "reason_code": "",
        "scan_strategy": "fast_strong",
    }


def test_build_share_evidence_result_payload_uses_shared_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_types
    from application.usecases.share_resolver.flow_types import ShareEvidenceState

    marker = ShareEvidenceState(
        file_sig="共享签名",
        reason="共享原因",
        reason_code="shared-code",
    )
    seen: dict[str, Any] = {}

    def _fake_share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
        seen["payload"] = payload
        return marker

    monkeypatch.setattr(
        flow_types,
        "share_evidence_state_from_payload",
        _fake_share_evidence_state_from_payload,
        raising=False,
    )

    result = flow_types.build_share_evidence_result_payload(reason="raw", scan_strategy="deep1")

    assert seen["payload"] == {"reason": "raw", "scan_strategy": "deep1"}
    assert result == {
        "reason": "共享原因",
        "scan_strategy": "deep1",
        "file_sig": "共享签名",
        "reason_code": "shared-code",
    }


def test_candidate_build_context_from_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import candidate_build_context_from_payload

    used_year_marker = object()
    payload = {
        "q_title": None,
        "q_year": 2024,
        "used_title": None,
        "used_year": used_year_marker,
        "used_mt": None,
        "used_season": "2",
        "force_mt": "tv",
        "selected_hints": ("a", "b"),
        "has_main_hint": 1,
        "cached_strong": [],
        "cached_weak": {"tmdb_id": 9},
        "evidence_level": "3",
        "evidence_level_desc": None,
        "count_mismatch": 1,
    }

    state = candidate_build_context_from_payload(payload)

    assert state.q_title == ""
    assert state.q_year == 2024
    assert state.used_title == ""
    assert state.used_year is None
    assert state.used_mt == ""
    assert state.used_season == 2
    assert state.force_mt == "tv"
    assert state.selected_hints == ["a", "b"]
    assert state.has_main_hint is True
    assert state.cached_strong is None
    assert state.cached_weak == {"tmdb_id": 9}
    assert state.evidence_level == 3
    assert state.evidence_level_desc == ""
    assert state.count_mismatch is True


def test_candidate_build_context_from_payload_normalizes_numeric_fields() -> None:
    from application.usecases.share_resolver.flow_types import candidate_build_context_from_payload

    state = candidate_build_context_from_payload(
        {
            "q_year": "2024",
            "used_year": object(),
            "used_season": "2",
        }
    )

    assert state.q_year == 2024
    assert state.used_year is None
    assert state.used_season == 2


def test_payload_state_parsers_drop_scalar_candidate_and_hint_lists() -> None:
    from application.usecases.share_resolver.flow_types import (
        candidate_build_context_from_payload,
        candidate_decision_state_from_payload,
        finalize_branch_state_from_payload,
        tmdb_candidate_pack_from_payload,
    )

    context_state = candidate_build_context_from_payload({"selected_hints": "Dune"})
    candidate_state = tmdb_candidate_pack_from_payload(
        {
            "cands_all": {"tmdb_id": 42},
            "cands_show": "bad-candidates",
            "selected_hints": {"hint": "Dune"},
        }
    )
    finalize_state = finalize_branch_state_from_payload(
        {
            "cands_all": {"tmdb_id": 42},
            "cands_show": "bad-candidates",
        }
    )
    decision_state = candidate_decision_state_from_payload({"cands_all": {"tmdb_id": 42}})

    assert context_state.selected_hints == []
    assert candidate_state.cands_all == []
    assert candidate_state.cands_show == []
    assert candidate_state.selected_hints == []
    assert finalize_state.cands_all == []
    assert finalize_state.cands_show == []
    assert decision_state.cands_all == []


def test_build_candidate_build_context_payload_normalizes_defaults() -> None:
    from application.usecases.share_resolver.flow_types import build_candidate_build_context_payload

    payload = build_candidate_build_context_payload(
        q_title="Dune",
        q_year="2024",
        force_mt="tv",
        season_hint_eff="2",
        selected_hints=("主线索",),
        has_main_hint=1,
        cached_strong=[],
        cached_weak={"tmdb_id": 9},
        evidence_level="3",
        count_mismatch=1,
    )

    assert payload == {
        "q_title": "Dune",
        "q_year": 2024,
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "tv",
        "used_season": 2,
        "force_mt": "tv",
        "selected_hints": ["主线索"],
        "has_main_hint": True,
        "cached_strong": None,
        "cached_weak": {"tmdb_id": 9},
        "evidence_level": 3,
        "evidence_level_desc": "",
        "count_mismatch": True,
    }


def test_finalize_branch_state_from_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import finalize_branch_state_from_payload

    payload = {
        "kind": None,
        "out": [],
        "note": None,
        "from_source": None,
        "used_title": None,
        "used_year": "2024",
        "used_mt": None,
        "used_season": "2",
        "cands_all": [{"tmdb_id": 1}],
        "cands_show": ("x",),
        "picked": [],
        "ok_pick": 1,
        "auto_strength": None,
        "decision": None,
        "decision_code": None,
        "finish_tmdb_id": "42",
        "finish_media_type": None,
        "tmdb_id": "7",
        "media_type": None,
    }

    state = finalize_branch_state_from_payload(payload)

    assert state.kind == ""
    assert state.out == {}
    assert state.note == ""
    assert state.from_source == ""
    assert state.used_title == ""
    assert state.used_year == 2024
    assert state.used_mt == ""
    assert state.used_season == 2
    assert state.cands_all == [{"tmdb_id": 1}]
    assert state.cands_show == ["x"]
    assert state.picked is None
    assert state.ok_pick is True
    assert state.auto_strength == ""
    assert state.decision == ""
    assert state.decision_code == ""
    assert state.finish_tmdb_id == 42
    assert state.finish_media_type == ""
    assert state.tmdb_id == 7
    assert state.media_type == ""


def test_build_finalize_branch_payload_normalizes_payload() -> None:
    from application.usecases.share_resolver.flow_types import build_finalize_branch_payload

    payload = build_finalize_branch_payload(
        kind=None,
        out=[],
        note=None,
        from_source=None,
        used_title=None,
        used_year="2024",
        used_mt=None,
        used_season="2",
        cands_all=({"tmdb_id": 1},),
        cands_show=("x",),
        picked=[],
        ok_pick=1,
        auto_strength=None,
        decision=None,
        decision_code=None,
        finish_tmdb_id="42",
        finish_media_type=None,
        tmdb_id="7",
        media_type=None,
    )

    assert payload == {
        "kind": "",
        "out": {},
        "note": "",
        "from_source": "",
        "used_title": "",
        "used_year": 2024,
        "used_mt": "",
        "used_season": 2,
        "cands_all": [{"tmdb_id": 1}],
        "cands_show": ["x"],
        "picked": None,
        "ok_pick": True,
        "auto_strength": "",
        "decision": "",
        "decision_code": "",
        "finish_tmdb_id": 42,
        "finish_media_type": "",
        "tmdb_id": 7,
        "media_type": "",
    }


def test_build_hint_pack_delegates_to_hints_pack_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import hints_pack_flow
    from application.usecases.share_resolver.hints import hints_core

    called: dict[str, Any] = {}

    def fake_build_hint_pack(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return {"clean_title": "来自 flow"}

    monkeypatch.setattr(hints_pack_flow, "build_hint_pack", fake_build_hint_pack)

    result = hints_core.build_hint_pack(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="Dune",
        season_hint=1,
        best={},
    )

    assert result == {"clean_title": "来自 flow"}
    assert called["kwargs"]["share_url"] == "https://115.com/s/demo"


@pytest.mark.asyncio
async def test_fetch_share_evidence_delegates_to_snapshot_scan_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import snapshot, snapshot_scan_flow

    called: dict[str, Any] = {}

    async def fake_fetch_share_evidence(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return {"ok": True, "scan_strategy": "mock"}

    monkeypatch.setattr(snapshot_scan_flow, "fetch_share_evidence", fake_fetch_share_evidence)

    result = await snapshot.fetch_share_evidence(share_url="u", share_code="s", receive_code="r", decision_trace=["a"])

    assert result == {"ok": True, "scan_strategy": "mock"}
    assert called["kwargs"]["share_code"] == "s"


@pytest.mark.asyncio
async def test_build_candidate_sets_delegates_to_tmdb_candidate_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import tmdb_candidate_flow, tmdb_lookup

    called: dict[str, Any] = {}

    async def fake_build_candidate_sets(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return {"cands_all": [{"tmdb_id": 1}]}

    monkeypatch.setattr(tmdb_candidate_flow, "build_candidate_sets", fake_build_candidate_sets)

    result = await tmdb_lookup.build_candidate_sets(
        hints_main=["Dune"],
        hints_msg=[],
        hints_extra=[],
        hints2=["Dune"],
        q_title="Dune",
        q_year=2024,
        force_mt="movie",
    )

    assert result == {"cands_all": [{"tmdb_id": 1}]}
    assert called["kwargs"]["q_title"] == "Dune"


@pytest.mark.asyncio
async def test_decide_best_candidate_delegates_to_decision_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import decide, decision_rules

    called: dict[str, Any] = {}

    async def fake_decide_best_candidate(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return {"ok_pick": True, "decision": "auto_bind"}

    monkeypatch.setattr(decision_rules, "decide_best_candidate", fake_decide_best_candidate)

    result = await decide.decide_best_candidate(
        cands_all=[{"tmdb_id": 1, "score": 0.99}],
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        has_main_hint=True,
        selected_hints_count=1,
    )

    assert result == {"ok_pick": True, "decision": "auto_bind"}
    assert called["kwargs"]["used_mt"] == "movie"


def test_decide_run_initial_decision_rules_delegates_to_decision_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import decide, decision_rules

    called: dict[str, Any] = {}
    marker = (3, "movie", {"ctx": "shared"}, 1, True, "AUTO_BIND_STRONG_EQ", True, False)

    def fake_run_initial_decision_rules(**kwargs: Any) -> Any:
        called["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(decision_rules, "run_initial_decision_rules", fake_run_initial_decision_rules)
    monkeypatch.setattr(
        decide,
        "_build_auto_pick_context",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("legacy private implementation should not run")),
    )

    result = decide._run_initial_decision_rules(
        cands_all=[{"tmdb_id": 1}],
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        has_main_hint=True,
        selected_hints_count=1,
        cands_show_count=1,
        evidence_level=3,
        standard_rate=0.8,
        episode_set=[1, 2],
        episode_best_files=[],
        episode_dup_count=0,
        count_mismatch=False,
    )

    assert result is marker
    assert called["kwargs"]["used_mt"] == "movie"


@pytest.mark.asyncio
async def test_decide_best_candidate_impl_delegates_to_decision_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import decide, decision_rules

    called: dict[str, Any] = {}
    marker = {"ok_pick": True, "decision": "auto_bind", "decision_code": "AUTO_BIND_STRONG_EQ"}

    async def fake_decide_best_candidate(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(decision_rules, "decide_best_candidate", fake_decide_best_candidate)
    monkeypatch.setattr(
        decide,
        "_run_initial_decision_rules",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("legacy private implementation should not run")),
    )

    result = await decide._decide_best_candidate_impl(
        cands_all=[{"tmdb_id": 1, "score": 0.99}],
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        has_main_hint=True,
        selected_hints_count=1,
        cands_show_count=1,
        evidence_level=3,
        evidence_level_desc="L3",
        standard_rate=0.8,
        episode_set=[1, 2],
        episode_best_files=[],
        episode_dup_count=0,
        count_mismatch=False,
    )

    assert result is marker
    assert called["kwargs"]["used_mt"] == "movie"


@pytest.mark.asyncio
async def test_finalize_delegates_to_local_finalize_impl(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import persist

    called: dict[str, Any] = {}

    async def fake_finalize_impl(**kwargs: Any) -> dict[str, Any]:
        called["kwargs"] = kwargs
        return {"ok": True, "decision": "auto_bind"}

    monkeypatch.setattr(persist, "_finalize_impl", fake_finalize_impl)

    result = await persist.finalize(
        chat_id=1,
        user_id=2,
        share_url="https://115.com/s/demo",
        share_code="demo",
        receive_code="pw",
        file_sig="sig",
        share_title="Dune",
        filename="Dune.mkv",
        hint_name="Dune",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        evidence_temp_unavailable=False,
        evidence_weak=False,
        has_msg_hints=True,
        decision_trace=[],
        cands_all=[{"tmdb_id": 1}],
        cands_show=[{"tmdb_id": 1}],
        picked={"tmdb_id": 1},
        ok_pick=True,
        auto_strength="strong",
    )

    assert result == {"ok": True, "decision": "auto_bind"}
    assert called["kwargs"]["share_code"] == "demo"
