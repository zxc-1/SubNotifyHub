from __future__ import annotations

from typing import Any

import pytest

from application.usecases.share_resolver.flow_types import ResolveShareCommand, ResolveShareState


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


class _RecordingBiz(_Biz):
    def __init__(self) -> None:
        self.warn_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def warn(self, *args: Any, **kwargs: Any) -> None:
        self.warn_calls.append((args, kwargs))


@pytest.mark.asyncio
async def test_build_candidate_pack_passes_none_for_bad_q_year() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    state = ResolveShareState(q_title="Dune", force_mt="movie")
    state.q_year = "bad-year"  # type: ignore[assignment]
    captured: dict[str, Any] = {}

    async def _build_candidate_sets_func(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"cands_all": [], "cands_show": []}

    await flow_candidate_helpers._build_candidate_pack(
        state,
        {"seed_candidates": []},
        build_candidate_sets_func=_build_candidate_sets_func,
        biz=_Biz(),
    )

    assert captured["q_year"] is None


@pytest.mark.asyncio
async def test_run_decision_stage_normalizes_bad_numeric_state_fields() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    state = ResolveShareState(
        q_title="Dune",
        used_title="Dune",
        used_mt="movie",
        cands_all=[{"tmdb_id": 1, "title": "Dune", "media_type": "movie"}],
    )
    state.q_year = "bad-q-year"  # type: ignore[assignment]
    state.used_year = "bad-used-year"  # type: ignore[assignment]
    state.used_season = "bad-season"  # type: ignore[assignment]
    state.evidence_level = "bad-level"  # type: ignore[assignment]
    state.standard_rate = "bad-rate"  # type: ignore[assignment]
    state.episode_dup_count = "bad-dup-count"  # type: ignore[assignment]
    captured: dict[str, Any] = {}

    async def _decide_best_candidate_func(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "ok_pick": True,
            "decision": "auto_bind",
            "auto_strength": "strong",
            "picked": {"tmdb_id": 1, "title": "Dune", "media_type": "movie"},
        }

    await flow_candidate_helpers._run_decision_stage(
        state,
        decide_best_candidate_func=_decide_best_candidate_func,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert captured["q_year"] is None
    assert captured["used_year"] is None
    assert captured["used_season"] is None
    assert captured["evidence_level"] == 0
    assert captured["standard_rate"] == 0.0
    assert captured["episode_dup_count"] == 0


@pytest.mark.asyncio
async def test_resolve_candidate_flow_normalizes_bad_pre_resolve_numeric_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    async def _prepare_candidate_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    captured: dict[str, Any] = {}

    async def _pre_resolve_func(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"cached_fp_tid": None}

    done = {"done": True}

    monkeypatch.setattr(flow_candidate_helpers, "_cache_hit_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_prepare_candidate_context", _prepare_candidate_context, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_pre_resolve_branch", lambda *args, **kwargs: done, raising=False)

    state = ResolveShareState(q_title="Dune")
    state.q_year = "bad-q-year"  # type: ignore[assignment]
    state.season_hint_eff = "bad-season"  # type: ignore[assignment]
    state.video_count = "bad-video-count"  # type: ignore[assignment]

    result = await flow_candidate_helpers.resolve_candidate_flow(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        state,
        resolve_from_caches_initial_func=lambda **_kwargs: None,
        resolve_from_caches_with_sig_func=lambda **_kwargs: None,
        fetch_share_evidence_func=lambda **_kwargs: None,
        build_hint_pack_func=lambda **_kwargs: None,
        pre_resolve_func=_pre_resolve_func,
        build_candidate_sets_func=lambda **_kwargs: None,
        decide_best_candidate_func=lambda **_kwargs: None,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result is done
    assert captured["q_year"] is None
    assert captured["season_hint_eff"] is None
    assert captured["video_count"] == 0


@pytest.mark.asyncio
async def test_resolve_candidate_flow_finalize_normalizes_bad_used_year_and_season(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    async def _prepare_candidate_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _pre_resolve_func(**_kwargs: Any) -> dict[str, Any]:
        return {"cached_fp_tid": None}

    async def _build_candidate_pack(
        state: Any,
        pre0: dict[str, Any],
        *,
        build_candidate_sets_func: Any,
        biz: Any,
    ) -> dict[str, Any]:
        del pre0, build_candidate_sets_func, biz
        state.used_title = "Dune"
        state.used_year = "bad-used-year"
        state.used_mt = "tv"
        state.used_season = "bad-season"
        state.cands_all = [{"tmdb_id": 1, "title": "Dune", "media_type": "tv"}]
        state.cands_show = [{"tmdb_id": 1, "title": "Dune", "media_type": "tv"}]
        return {}

    async def _run_decision_stage(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok_pick": True,
            "decision": "auto_bind",
            "auto_strength": "strong",
            "picked": {"tmdb_id": 1, "title": "Dune", "media_type": "tv"},
        }

    monkeypatch.setattr(flow_candidate_helpers, "_cache_hit_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_prepare_candidate_context", _prepare_candidate_context, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_pre_resolve_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_build_candidate_pack", _build_candidate_pack, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_external_lock_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_filter_tv_candidates", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_log_candidate_pack", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_run_decision_stage", _run_decision_stage, raising=False)

    result = await flow_candidate_helpers.resolve_candidate_flow(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        ResolveShareState(q_title="Dune"),
        resolve_from_caches_initial_func=lambda **_kwargs: None,
        resolve_from_caches_with_sig_func=lambda **_kwargs: None,
        fetch_share_evidence_func=lambda **_kwargs: None,
        build_hint_pack_func=lambda **_kwargs: None,
        pre_resolve_func=_pre_resolve_func,
        build_candidate_sets_func=lambda **_kwargs: None,
        decide_best_candidate_func=lambda **_kwargs: None,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result["used_year"] is None
    assert result["used_season"] is None
    assert result["used_title"] == "Dune"
    assert result["used_mt"] == "tv"


@pytest.mark.asyncio
async def test_resolve_candidate_flow_finalize_uses_state_candidates_when_decision_candidates_are_bad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    async def _prepare_candidate_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _pre_resolve_func(**_kwargs: Any) -> dict[str, Any]:
        return {"cached_fp_tid": None}

    state_candidates = [{"tmdb_id": 1, "title": "Dune", "media_type": "movie"}]

    async def _build_candidate_pack(
        state: Any,
        pre0: dict[str, Any],
        *,
        build_candidate_sets_func: Any,
        biz: Any,
    ) -> dict[str, Any]:
        del pre0, build_candidate_sets_func, biz
        state.used_title = "Dune"
        state.used_mt = "movie"
        state.cands_all = list(state_candidates)
        state.cands_show = list(state_candidates)
        return {}

    async def _run_decision_stage(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok_pick": True,
            "decision": "auto_bind",
            "auto_strength": "strong",
            "picked": state_candidates[0],
            "cands_all": {"tmdb_id": 99},
        }

    monkeypatch.setattr(flow_candidate_helpers, "_cache_hit_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_prepare_candidate_context", _prepare_candidate_context, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_pre_resolve_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_build_candidate_pack", _build_candidate_pack, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_external_lock_branch", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_filter_tv_candidates", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_log_candidate_pack", lambda *args, **kwargs: None, raising=False)
    monkeypatch.setattr(flow_candidate_helpers, "_run_decision_stage", _run_decision_stage, raising=False)

    result = await flow_candidate_helpers.resolve_candidate_flow(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        ResolveShareState(q_title="Dune"),
        resolve_from_caches_initial_func=lambda **_kwargs: None,
        resolve_from_caches_with_sig_func=lambda **_kwargs: None,
        fetch_share_evidence_func=lambda **_kwargs: None,
        build_hint_pack_func=lambda **_kwargs: None,
        pre_resolve_func=_pre_resolve_func,
        build_candidate_sets_func=lambda **_kwargs: None,
        decide_best_candidate_func=lambda **_kwargs: None,
        upsert_mapping_func=lambda **_kwargs: None,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert result["cands_all"] == state_candidates


@pytest.mark.asyncio
async def test_guard_cache_conflict_writes_downgrade_when_q_year_is_bad() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    state = ResolveShareState(
        share_code="share-code",
        receive_code="receive-code",
        cached_strong={
            "tmdb_id": 42,
            "media_type": "movie",
            "title": "Dune Movie",
            "confidence": 0.9,
        },
        q_title="Dune",
        force_mt="tv",
    )
    state.q_year = "bad-year"  # type: ignore[assignment]
    captured: dict[str, Any] = {}

    def _upsert_mapping_func(**kwargs: Any) -> None:
        captured.update(kwargs)

    await flow_candidate_helpers._guard_cache_conflict(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        state,
        upsert_mapping_func=_upsert_mapping_func,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert captured["tmdb_id"] == 42
    assert captured["evidence_year"] is None
    assert state.cached_strong is None
    assert state.cached_weak is not None


@pytest.mark.asyncio
async def test_guard_cache_conflict_clears_bad_cached_tmdb_id() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    state = ResolveShareState(
        share_code="share-code",
        receive_code="receive-code",
        cached_strong={
            "tmdb_id": "bad-tmdb-id",
            "media_type": "movie",
            "title": "Dune Movie",
            "confidence": 0.9,
        },
        q_title="Dune",
        force_mt="tv",
    )
    captured: dict[str, Any] = {}

    def _upsert_mapping_func(**kwargs: Any) -> None:
        captured.update(kwargs)

    await flow_candidate_helpers._guard_cache_conflict(
        ResolveShareCommand(chat_id=1, user_id=2, share_url="https://115.com/s/demo"),
        state,
        upsert_mapping_func=_upsert_mapping_func,
        biz=_Biz(),
        logger=_Logger(),
    )

    assert captured == {}
    assert state.cached_strong is None


def test_log_decision_result_normalizes_bad_evidence_level_for_manual_warn() -> None:
    from application.usecases.share_resolver import flow_candidate_helpers

    state = ResolveShareState(
        cands_show=[{"tmdb_id": 1, "title": "Dune", "score": 0.7, "coverage": 0.8}],
        evidence_level_desc="bad evidence level from dirty state",
    )
    state.evidence_level = "bad-level"  # type: ignore[assignment]
    biz = _RecordingBiz()

    flow_candidate_helpers._log_decision_result(
        {"ok_pick": False, "auto_strength": "weak", "decision_code": "NEED_MANUAL"},
        state,
        biz=biz,
        logger=_Logger(),
    )

    assert len(biz.warn_calls) == 1
    assert biz.warn_calls[0][1]["evidence_level"] == 0
