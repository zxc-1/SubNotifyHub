from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest


def test_share_resolver_sources_no_longer_keep_lock_and_result_builders() -> None:
    flow_source = Path("application/usecases/share_resolver/flow_candidate_helpers.py").read_text(encoding="utf-8")
    decision_source = Path("application/usecases/share_resolver/decision_rules.py").read_text(encoding="utf-8")

    assert "def _extract_locked_candidate" not in flow_source
    assert "def _external_lock_branch" not in flow_source
    assert "def _locked_branch_payload" not in flow_source
    assert "def _build_decision_result" not in decision_source
    assert "def _empty_decision_result" not in decision_source


def test_tmdb_candidate_pack_parser_normalizes_payload() -> None:
    from application.usecases.share_resolver import flow_types

    parser = getattr(flow_types, "tmdb_candidate_pack_from_payload", None)
    assert parser is not None, "缺少 tmdb candidate payload parser"

    state = parser(
        {
            "cands_all": ({"tmdb_id": 1},),
            "cands_show": None,
            "used_title": None,
            "used_year": "2024",
            "used_mt": None,
            "used_season": "2",
            "selected_hints": ("主提示",),
            "has_main_hint": 1,
            "hint_src": [("主提示", "main")],
            "skip_stage_b_reason": None,
            "locked": 1,
            "locked_tmdb_id": "7",
            "decision_name": None,
            "auto_pick": 1,
            "used_match_context": {"used_title": "Dune", "used_year": "2024", "used_mt": "movie", "used_season": "2"},
        }
    )

    assert state.cands_all == [{"tmdb_id": 1}]
    assert state.cands_show == []
    assert state.used_title == ""
    assert state.used_year == 2024
    assert state.used_mt == ""
    assert state.used_season == 2
    assert state.selected_hints == ["主提示"]
    assert state.has_main_hint is True
    assert state.hint_src == {}
    assert state.skip_stage_b_reason == ""
    assert state.locked is True
    assert state.locked_tmdb_id == 7
    assert state.decision_name == ""
    assert state.auto_pick is True
    assert state.used_match_context == {
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": 2,
    }


def test_tmdb_candidate_payload_builder_normalizes_shape() -> None:
    from application.usecases.share_resolver import flow_types

    builder = getattr(flow_types, "build_tmdb_candidate_payload", None)
    assert builder is not None, "缺少 tmdb candidate payload builder"

    payload = builder(
        cands_all=({"tmdb_id": 1},),
        cands_show=({"tmdb_id": 2},),
        used_title=None,
        used_year="2024",
        used_mt=None,
        used_season="2",
        selected_hints=("主提示",),
        has_main_hint=1,
        hint_src={"主提示": "main"},
        skip_stage_b_reason=None,
        locked=1,
        locked_tmdb_id="7",
        decision_name=None,
        auto_pick=1,
        used_match_context={"used_title": "Dune", "used_year": "2024", "used_mt": "movie", "used_season": "2"},
    )

    assert payload == {
        "cands_all": [{"tmdb_id": 1}],
        "cands_show": [{"tmdb_id": 2}],
        "used_title": "",
        "used_year": 2024,
        "used_mt": "",
        "used_season": 2,
        "selected_hints": ["主提示"],
        "has_main_hint": True,
        "hint_src": {"主提示": "main"},
        "skip_stage_b_reason": "",
        "locked": True,
        "locked_tmdb_id": 7,
        "lock_reason": "",
        "lock_external_id": "",
        "lock_provider": "",
        "lock_stage": "",
        "decision_name": "",
        "auto_pick": True,
        "used_match_context": {
            "used_title": "Dune",
            "used_year": 2024,
            "used_mt": "movie",
            "used_season": 2,
        },
    }


@pytest.mark.asyncio
async def test_tmdb_candidate_flow_uses_shared_payload_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import tmdb_candidate_flow

    async def _fake_lookup_flow(**_kwargs: Any) -> dict[str, Any]:
        return {
            "cands_all": [{"tmdb_id": 1}],
            "cands_show": [{"tmdb_id": 1}],
            "used_title": "raw-title",
            "used_year": "2024",
            "used_mt": "movie",
            "used_season": "1",
            "selected_hints": ["raw-hint"],
            "has_main_hint": False,
            "hint_src": {"raw-hint": "main"},
            "skip_stage_b_reason": "raw",
        }

    monkeypatch.setattr(
        tmdb_candidate_flow,
        "_tmdb_lookup_flow_module",
        lambda: SimpleNamespace(tmdb=None, build_candidate_sets_flow=_fake_lookup_flow),
    )
    monkeypatch.setattr(
        tmdb_candidate_flow,
        "build_tmdb_candidate_payload",
        lambda **_kwargs: {
            "cands_all": [{"tmdb_id": 9}],
            "cands_show": [{"tmdb_id": 9}],
            "used_title": "shared-title",
            "used_year": 2025,
            "used_mt": "tv",
            "used_season": 3,
            "selected_hints": ["shared-hint"],
            "has_main_hint": True,
            "hint_src": {"shared-hint": "main"},
            "skip_stage_b_reason": "shared",
            "locked": False,
            "locked_tmdb_id": None,
        },
        raising=False,
    )

    result = await tmdb_candidate_flow.build_candidate_sets(
        q_title="Dune",
        q_year=2024,
        force_mt="movie",
        season_hint_eff=1,
        seed_candidates=None,
    )

    assert result["used_title"] == "shared-title"
    assert result["selected_hints"] == ["shared-hint"]


@pytest.mark.asyncio
async def test_flow_candidate_helpers_use_tmdb_payload_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import flow_candidate_helpers
    from application.usecases.share_resolver.flow_types import ResolveShareState

    async def _fake_build_candidate_sets(**_kwargs: Any) -> dict[str, Any]:
        return {
            "cands_all": [{"tmdb_id": 1}],
            "cands_show": [{"tmdb_id": 1}],
            "used_title": "raw-title",
            "used_year": "2024",
            "used_mt": "movie",
            "used_season": "1",
            "selected_hints": ["raw-hint"],
            "has_main_hint": False,
            "hint_src": {"raw-hint": "main"},
            "skip_stage_b_reason": "raw",
        }

    monkeypatch.setattr(
        flow_candidate_helpers,
        "tmdb_candidate_pack_from_payload",
        lambda _payload: SimpleNamespace(
            cands_all=[{"tmdb_id": 9}],
            cands_show=[{"tmdb_id": 9}],
            used_title="shared-title",
            used_year=2025,
            used_mt="tv",
            used_season=3,
            selected_hints=["shared-hint"],
            has_main_hint=True,
            hint_src={"shared-hint": "main"},
            skip_stage_b_reason="shared",
            locked=False,
            locked_tmdb_id=None,
            lock_reason="",
            lock_external_id="",
            lock_provider="",
            lock_stage="",
        ),
        raising=False,
    )

    state = ResolveShareState(
        hints_main=["主提示"],
        hints_msg=[],
        hints_extra=[],
        hints2=["主提示"],
        q_title="Dune",
        q_year=2024,
        force_mt="movie",
    )

    result = await flow_candidate_helpers._build_candidate_pack(
        state,
        {"seed_candidates": None},
        build_candidate_sets_func=_fake_build_candidate_sets,
        biz=SimpleNamespace(step=lambda *_args, **_kwargs: None),
    )

    assert state.used_title == "shared-title"
    assert state.used_year == 2025
    assert state.used_mt == "tv"
    assert result["selected_hints"] == ["shared-hint"]
