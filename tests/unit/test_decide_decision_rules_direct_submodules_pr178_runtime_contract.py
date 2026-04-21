from __future__ import annotations

import asyncio
import importlib

from tests.unit.test_decide_decision_rules_direct_submodules_pr178 import (
    DECIDE_PATH,
    DECISION_RESULT_BUILDER_PATH,
    DECISION_RULES_PATH,
)


def test_decide_and_decision_rules_sources_use_direct_submodule_imports() -> None:
    decide_source = DECIDE_PATH.read_text(encoding="utf-8")
    decision_rules_source = DECISION_RULES_PATH.read_text(encoding="utf-8")
    decision_result_builder_source = DECISION_RESULT_BUILDER_PATH.read_text(encoding="utf-8")

    assert "from . import decision_rules" not in decide_source
    assert 'import_module("application.usecases.share_resolver.decision_rules")' in decide_source
    assert "compat_decision_ports_runtime" not in decide_source
    assert "return _decision_rules_module()._build_auto_pick_context(" in decide_source
    assert "return _decision_rules_module()._empty_decision_result(cands_all)" in decide_source
    assert "return _decision_rules_module()._pick_auto_candidate(" in decide_source
    assert "return _decision_rules_module()._ui_candidate_count(cands_show_count, cands_all)" in decide_source
    assert "return _decision_rules_module()._build_decision_result(" in decide_source
    assert "return _decision_rules_module()._apply_auto_strength_rules(" in decide_source
    assert "return _decision_rules_module()._apply_evidence_gate(" in decide_source
    assert "return _decision_rules_module()._compute_auto_metrics(" in decide_source
    assert "mod = _decision_rules_module()" in decide_source
    assert "return mod._episode_aware_fastpass(" in decide_source
    assert "return _decision_rules_module()._mk_scored_candidates(" in decide_source
    assert "return await mod._maybe_fill_top_year_and_repick(" in decide_source
    assert "return await mod._maybe_rescore_top_candidates(" in decide_source
    assert "return await mod._single_candidate_auto_upgrade(" in decide_source
    assert "tmdb_matcher_factory=_resolve_tmdb_matcher" in decide_source
    assert "tmdb_detail_fetcher=tmdb_detail_safe" in decide_source
    assert "return _decision_rules_module()._maybe_apply_strong_eq(" in decide_source
    assert "return _decision_rules_module()._maybe_enable_weak_single_auto_subscribe(" in decide_source
    assert "return _decision_rules_module()._resolve_decision_name(" in decide_source
    assert "def __getattr__(name: str):" in decide_source
    assert "_DECISION_RULES_EXPORTS" in decide_source
    assert "_COLLISION_TOKENS = {" not in decide_source
    assert "class SingleCandidateUpgradeResult" not in decide_source
    assert "class CandidateShim" not in decide_source
    assert "def _infer_year_from_title(" not in decide_source
    assert "def _get_coverage(" not in decide_source
    assert "def _score_eff(" not in decide_source
    assert "def _is_collision_risky(" not in decide_source

    assert "from . import decide as decide_module" not in decision_rules_source
    assert "from .decide import logger" not in decision_rules_source
    assert 'import_module("application.usecases.share_resolver.decide")' not in decision_rules_source
    assert 'import_module("application.usecases.share_resolver.ports_access")' not in decision_rules_source
    assert "get_biz_logger_adapter(__name__)" in decision_rules_source
    assert "from .decision_policy import (" in decision_rules_source
    assert "from .decision_result import (" in decision_rules_source
    assert "from .decision_ports import _tmdb_matcher" in decision_rules_source
    assert "from .decision_result_builder import (" not in decision_rules_source
    assert "def _empty_decision_result(" not in decision_rules_source
    assert "def _pick_auto_candidate(" not in decision_rules_source
    assert "def _ui_candidate_count(" not in decision_rules_source
    assert "def _build_decision_result(" not in decision_rules_source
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
    assert "def empty_decision_result(" in decision_result_builder_source
    assert "def build_decision_result(" in decision_result_builder_source


def test_decide_live_private_exports_follow_decision_rules_runtime() -> None:
    decide = importlib.import_module("application.usecases.share_resolver.decide")
    decision_rules = importlib.import_module("application.usecases.share_resolver.decision_rules")
    pre_resolve_support = importlib.import_module("application.usecases.share_resolver.pre_resolve_support")

    assert decide._COLLISION_TOKENS is decision_rules._COLLISION_TOKENS
    assert decide.CandidateShim is pre_resolve_support.CandidateShim
    assert decide.SingleCandidateUpgradeResult is decision_rules.SingleCandidateUpgradeResult
    assert decide._infer_year_from_title is decision_rules._infer_year_from_title
    assert decide._get_coverage is decision_rules._get_coverage
    assert decide._score_eff is decision_rules._score_eff
    assert decide._is_collision_risky is decision_rules._is_collision_risky


def test_decide_async_helpers_keep_local_tmdb_fallback_for_decision_policy(monkeypatch) -> None:
    from application.usecases.share_resolver import decide as decide_module
    from core.exceptions.base import ConfigurationError

    seen: list[str] = []

    class _FallbackMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("decide.tmdb.should_auto_pick")
            return True

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("decide.tmdb.score_candidate_meta")
            return 0.97, 0.93, None

    monkeypatch.setattr(
        decide_module,
        "tmdb",
        lambda: (_ for _ in ()).throw(ConfigurationError("boom")),
    )
    monkeypatch.setattr(decide_module, "_LOCAL_DECISION_TMDB", _FallbackMatcher())

    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    monkeypatch.setattr(decide_module, "tmdb_detail_safe", _tmdb_detail_safe)

    fill_top_year = asyncio.run(
        decide_module._maybe_fill_top_year_and_repick(
            ok_pick=True,
            q_year=2024,
            cands_all=[{"tmdb_id": 1, "media_type": "movie", "title": "Dune", "year": None}],
            ctx={"ctx": "live"},
        )
    )
    upgraded = asyncio.run(
        decide_module._single_candidate_auto_upgrade(
            picked={"tmdb_id": 1, "media_type": "movie", "title": "Dune"},
            cands_all=[{"tmdb_id": 1, "media_type": "movie", "title": "Dune"}],
            q_title="Dune",
            used_title="Dune",
            q_year=2024,
            force_mt="movie",
            has_main_hint=True,
            current_score=0.2,
            current_cov=0.1,
            current_gap=0.0,
        )
    )

    assert fill_top_year is True
    assert upgraded.upgraded is True
    assert upgraded.auto_score == 0.97
    assert upgraded.auto_cov == 0.93
    assert upgraded.auto_gap > 0.0
    assert seen == [
        "decide.tmdb.should_auto_pick",
        "decide.tmdb.score_candidate_meta",
    ]


def test_decide_compat_fallback_does_not_pollute_direct_decision_rules_runtime(monkeypatch) -> None:
    from application.usecases.share_resolver import decide as decide_module
    from application.usecases.share_resolver import decision_ports, decision_rules
    from core.exceptions.base import ConfigurationError

    seen: list[str] = []

    class _FallbackMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.should_auto_pick")
            return True

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.score_candidate_meta")
            return 0.97, 0.93, None

    class _DirectMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.should_auto_pick")
            return False

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.score_candidate_meta")
            return 0.91, 0.84, None

    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    monkeypatch.setattr(
        decide_module,
        "tmdb",
        lambda: (_ for _ in ()).throw(ConfigurationError("boom")),
    )
    monkeypatch.setattr(decide_module, "_LOCAL_DECISION_TMDB", _FallbackMatcher())
    monkeypatch.setattr(decide_module, "tmdb_detail_safe", _tmdb_detail_safe)

    monkeypatch.setattr(decision_ports, "_ports_tmdb", lambda: _DirectMatcher())
    monkeypatch.setattr(decision_rules, "tmdb_detail_safe", _tmdb_detail_safe)
    monkeypatch.setattr(
        decision_rules,
        "_run_initial_decision_rules",
        lambda **_kwargs: (3, "movie", {"ctx": "live"}, 1, True, "", False, False),
    )
    monkeypatch.setattr(
        decision_rules,
        "_pick_auto_candidate",
        lambda **kwargs: {
            "tmdb_id": kwargs["cands_all"][0]["tmdb_id"],
            "title": kwargs["cands_all"][0].get("title"),
            "year": kwargs["cands_all"][0].get("year"),
            "media_type": kwargs["cands_all"][0].get("media_type"),
            "score": kwargs["cands_all"][0].get("score", 0.0),
            "coverage": kwargs["cands_all"][0].get("coverage", 0.0),
            "gap": kwargs["cands_all"][0].get("gap", 0.0),
        },
    )
    monkeypatch.setattr(decision_rules, "_compute_auto_metrics", lambda **_kwargs: (0.2, 0.1, 0.0, 2024))
    monkeypatch.setattr(decision_rules, "_apply_auto_strength_rules", lambda **_kwargs: "weak")
    monkeypatch.setattr(
        decision_rules,
        "_apply_evidence_gate",
        lambda **kwargs: (
            kwargs["ok_pick"],
            kwargs["picked"],
            kwargs["auto_strength"],
            kwargs["auto_score"],
            kwargs["auto_cov"],
            kwargs["auto_gap"],
            False,
        ),
    )
    monkeypatch.setattr(
        decision_rules,
        "_resolve_decision_name",
        lambda **kwargs: "auto_bind" if kwargs["auto_strength"] == "strong" else "need_manual_pick",
    )
    monkeypatch.setattr(decision_rules, "_build_decision_result", lambda **kwargs: kwargs)

    compat_upgrade = asyncio.run(
        decide_module._single_candidate_auto_upgrade(
            picked={"tmdb_id": 1, "media_type": "movie", "title": "Dune"},
            cands_all=[{"tmdb_id": 1, "media_type": "movie", "title": "Dune"}],
            q_title="Dune",
            used_title="Dune",
            q_year=2024,
            force_mt="movie",
            has_main_hint=True,
            current_score=0.2,
            current_cov=0.1,
            current_gap=0.0,
        )
    )
    direct_result = asyncio.run(
        decision_rules.decide_best_candidate(
            cands_all=[{"tmdb_id": 1, "title": "Dune", "score": 0.2, "coverage": 0.1, "media_type": "movie"}],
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
        )
    )

    assert compat_upgrade.upgraded is True
    assert compat_upgrade.auto_score == 0.97
    assert direct_result["auto_score"] == 0.91
    assert direct_result["auto_cov"] == 0.84
    assert "fallback.score_candidate_meta" in seen
    assert "direct.should_auto_pick" in seen
    assert "direct.score_candidate_meta" in seen
    assert seen.count("fallback.score_candidate_meta") == 1


def test_decide_public_entry_keeps_local_tmdb_fallback_without_runtime_proxy(monkeypatch) -> None:
    from application.usecases.share_resolver import decide as decide_module
    from application.usecases.share_resolver import decision_ports, decision_rules
    from core.exceptions.base import ConfigurationError

    seen: list[str] = []

    class _FallbackMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.should_auto_pick")
            return True

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.score_candidate_meta")
            return 0.97, 0.93, None

    class _DirectMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.should_auto_pick")
            return False

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.score_candidate_meta")
            return 0.91, 0.84, None

    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    monkeypatch.setattr(
        decide_module,
        "tmdb",
        lambda: (_ for _ in ()).throw(ConfigurationError("boom")),
    )
    monkeypatch.setattr(decide_module, "_LOCAL_DECISION_TMDB", _FallbackMatcher())
    monkeypatch.setattr(decide_module, "tmdb_detail_safe", _tmdb_detail_safe)

    monkeypatch.setattr(decision_ports, "_ports_tmdb", lambda: _DirectMatcher())
    monkeypatch.setattr(
        decision_rules,
        "_run_initial_decision_rules",
        lambda **_kwargs: (3, "movie", {"ctx": "live"}, 1, True, "", False, False),
    )
    monkeypatch.setattr(
        decision_rules,
        "_pick_auto_candidate",
        lambda **kwargs: {
            "tmdb_id": kwargs["cands_all"][0]["tmdb_id"],
            "title": kwargs["cands_all"][0].get("title"),
            "year": kwargs["cands_all"][0].get("year"),
            "media_type": kwargs["cands_all"][0].get("media_type"),
            "score": kwargs["cands_all"][0].get("score", 0.0),
            "coverage": kwargs["cands_all"][0].get("coverage", 0.0),
            "gap": kwargs["cands_all"][0].get("gap", 0.0),
        },
    )
    monkeypatch.setattr(decision_rules, "_compute_auto_metrics", lambda **_kwargs: (0.2, 0.1, 0.0, 2024))
    monkeypatch.setattr(decision_rules, "_apply_auto_strength_rules", lambda **_kwargs: "weak")
    monkeypatch.setattr(
        decision_rules,
        "_apply_evidence_gate",
        lambda **kwargs: (
            kwargs["ok_pick"],
            kwargs["picked"],
            kwargs["auto_strength"],
            kwargs["auto_score"],
            kwargs["auto_cov"],
            kwargs["auto_gap"],
            False,
        ),
    )
    monkeypatch.setattr(
        decision_rules,
        "_resolve_decision_name",
        lambda **kwargs: "auto_bind" if kwargs["auto_strength"] == "strong" else "need_manual_pick",
    )
    monkeypatch.setattr(decision_rules, "_build_decision_result", lambda **kwargs: kwargs)

    decide_result = asyncio.run(
        decide_module.decide_best_candidate(
            cands_all=[{"tmdb_id": 1, "title": "Dune", "score": 0.2, "coverage": 0.1, "media_type": "movie"}],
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
        )
    )

    assert decide_result["auto_score"] == 0.97
    assert decide_result["auto_cov"] == 0.93
    assert "fallback.score_candidate_meta" in seen
    assert "direct.should_auto_pick" not in seen
    assert "direct.score_candidate_meta" not in seen


def test_decide_compat_runtime_does_not_pollute_direct_initial_path_during_overlap(monkeypatch) -> None:
    from application.usecases.share_resolver import decide as decide_module
    from application.usecases.share_resolver import decision_ports, decision_rules
    from core.exceptions.base import ConfigurationError

    seen: list[str] = []
    compat_entered = asyncio.Event()
    release_compat = asyncio.Event()

    class _FallbackMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.should_auto_pick")
            return True

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("fallback.score_candidate_meta")
            return 0.97, 0.93, None

    class _DirectMatcher:
        def should_auto_pick(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.should_auto_pick")
            return False

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            seen.append("direct.score_candidate_meta")
            return 0.91, 0.84, None

    async def _blocked_detail(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        compat_entered.set()
        await release_compat.wait()
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    monkeypatch.setattr(
        decide_module,
        "tmdb",
        lambda: (_ for _ in ()).throw(ConfigurationError("boom")),
    )
    monkeypatch.setattr(decide_module, "_LOCAL_DECISION_TMDB", _FallbackMatcher())
    monkeypatch.setattr(decide_module, "tmdb_detail_safe", _blocked_detail)
    monkeypatch.setattr(decision_ports, "_ports_tmdb", lambda: _DirectMatcher())

    async def _compat_task():
        return await decide_module._maybe_fill_top_year_and_repick(
            ok_pick=True,
            q_year=2024,
            cands_all=[{"tmdb_id": 1, "media_type": "movie", "title": "Dune", "year": None}],
            ctx={"ctx": "compat"},
        )

    async def _run_overlap():
        compat_task = asyncio.create_task(_compat_task())
        await compat_entered.wait()
        direct_result = decision_rules.run_initial_decision_rules(
            cands_all=[
                {"tmdb_id": 1, "score": 0.91, "coverage": 0.71, "media_type": "movie", "title": "Dune"},
                {"tmdb_id": 2, "score": 0.89, "coverage": 0.69, "media_type": "movie", "title": "Dune Part Two"},
            ],
            q_title="Dune",
            q_year=2024,
            used_title="Dune",
            used_year=2024,
            used_mt="movie",
            used_season=None,
            force_mt="movie",
            has_main_hint=True,
            selected_hints_count=1,
            cands_show_count=2,
            evidence_level=3,
            standard_rate=0.0,
            episode_set=[],
            episode_best_files=[],
            episode_dup_count=0,
            count_mismatch=False,
        )
        release_compat.set()
        compat_result = await compat_task
        return direct_result, compat_result

    direct_result, compat_result = asyncio.run(_run_overlap())

    assert direct_result[4] is False
    assert compat_result is True
    assert seen[0] == "direct.should_auto_pick"
    assert "fallback.should_auto_pick" in seen
