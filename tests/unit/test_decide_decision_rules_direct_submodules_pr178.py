from __future__ import annotations

import asyncio
import importlib
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DECIDE_PATH = ROOT / "application/usecases/share_resolver/decide.py"
DECISION_RULES_PATH = ROOT / "application/usecases/share_resolver/decision_rules.py"
DECISION_POLICY_PATH = ROOT / "application/usecases/share_resolver/decision_policy.py"
DECISION_RESULT_PATH = ROOT / "application/usecases/share_resolver/decision_result.py"
DECISION_PORTS_PATH = ROOT / "application/usecases/share_resolver/decision_ports.py"
DECISION_RESULT_BUILDER_PATH = ROOT / "application/usecases/share_resolver/decision_result_builder.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale decide helper::{name}")

    return _boom


def _constants_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.constants")
    for name in (
        "DECIDE_EVIDENCE_GATE_LEVEL",
        "DECIDE_FASTPASS_BATCH_MIN_COVERAGE",
        "DECIDE_FASTPASS_BATCH_MIN_EPISODE_COVERAGE",
        "DECIDE_FASTPASS_BATCH_MIN_EPISODE_SCORE",
        "DECIDE_FASTPASS_BATCH_MIN_EPISODES",
        "DECIDE_FASTPASS_BATCH_MIN_GAP",
        "DECIDE_FASTPASS_BATCH_MIN_SCORE",
        "DECIDE_FASTPASS_BATCH_MIN_STANDARD_RATE",
        "DECIDE_FASTPASS_STRICT_MIN_COVERAGE",
        "DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE",
        "DECIDE_FASTPASS_STRICT_MIN_GAP",
        "DECIDE_FASTPASS_STRICT_MIN_SCORE",
        "DECIDE_MIN_EVIDENCE_LEVEL",
        "DECIDE_RESCORE_MAX_GAP",
        "DECIDE_RESCORE_MIN_COVERAGE",
        "DECIDE_RESCORE_MIN_SCORE",
        "DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE",
        "DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE",
        "DECIDE_SINGLE_UPGRADE_GAP",
        "DECIDE_SINGLE_UPGRADE_MAX_YEAR_DIFF",
        "DECIDE_SINGLE_UPGRADE_MIN_COVERAGE",
        "DECIDE_SINGLE_UPGRADE_MIN_SCORE",
        "DECIDE_STRENGTH_MANY_CANDIDATES",
        "DECIDE_STRENGTH_MANY_CANDIDATES_MIN_GAP",
        "DECIDE_STRENGTH_MAX_YEAR_DIFF",
        "DECIDE_STRENGTH_SHORT_TITLE_MAX_LEN",
        "DECIDE_STRONG_EQ_MAX_YEAR_DIFF",
        "DECIDE_STRONG_EQ_MIN_COVERAGE",
        "DECIDE_STRONG_EQ_MIN_SCORE",
        "DECIDE_WEAK_SINGLE_AUTO_SUBSCRIBE_MIN_SCORE",
    ):
        setattr(module, name, 0)
    return module


def _load_decision_rules_with_stale_decide_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")

    def _ports_should_auto_pick(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.should_auto_pick")
        return False

    def _ports_score_candidate_meta(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.score_candidate_meta")
        return 0.95, 0.85, None

    ports_access_module.tmdb = lambda: SimpleNamespace(
        should_auto_pick=_ports_should_auto_pick,
        score_candidate_meta=_ports_score_candidate_meta,
    )

    gateways_module = ModuleType("application.usecases.share_resolver.gateways")

    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    gateways_module.tmdb_detail_safe = _tmdb_detail_safe

    live_decide = ModuleType("application.usecases.share_resolver.decide")

    def _should_auto_pick(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("decide.tmdb.should_auto_pick")
        return False

    def _score_candidate_meta(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("decide.tmdb.score_candidate_meta")
        return 0.91, 0.81, None

    live_decide.tmdb = lambda: SimpleNamespace(
        should_auto_pick=_should_auto_pick,
        score_candidate_meta=_score_candidate_meta,
    )
    live_decide._apply_auto_strength_rules = _raise_stale("decide._apply_auto_strength_rules")
    live_decide._apply_evidence_gate = _raise_stale("decide._apply_evidence_gate")
    live_decide._build_auto_pick_context = _raise_stale("decide._build_auto_pick_context")
    live_decide._build_decision_result = _raise_stale("decide._build_decision_result")
    live_decide._compute_auto_metrics = _raise_stale("decide._compute_auto_metrics")
    live_decide._empty_decision_result = _raise_stale("decide._empty_decision_result")
    live_decide._episode_aware_fastpass = _raise_stale("decide._episode_aware_fastpass")
    live_decide._maybe_apply_strong_eq = _raise_stale("decide._maybe_apply_strong_eq")
    live_decide._maybe_enable_weak_single_auto_subscribe = _raise_stale("decide._maybe_enable_weak_single_auto_subscribe")

    async def _identity_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs.get("ok_pick", False)

    live_decide._maybe_fill_top_year_and_repick = _raise_stale("decide._maybe_fill_top_year_and_repick")

    async def _rescore_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs["cands_all"], kwargs["ok_pick"]

    live_decide._maybe_rescore_top_candidates = _raise_stale("decide._maybe_rescore_top_candidates")
    live_decide._mk_scored_candidates = _raise_stale("decide._mk_scored_candidates")
    live_decide._pick_auto_candidate = _raise_stale("decide._pick_auto_candidate")
    live_decide._resolve_decision_name = _raise_stale("decide._resolve_decision_name")

    live_decide._single_candidate_auto_upgrade = _raise_stale("decide._single_candidate_auto_upgrade")
    live_decide._ui_candidate_count = _raise_stale("decide._ui_candidate_count")
    live_decide.logger = SimpleNamespace(detail=lambda *_args, **_kwargs: None)

    stale_decide = ModuleType("stale_decide")
    stale_decide.tmdb = _raise_stale("decide.tmdb")

    constants_module = _constants_module()

    pre_resolve_support_module = ModuleType("application.usecases.share_resolver.pre_resolve_support")

    class CandidateShim:  # type: ignore[no-redef]
        def __init__(
            self,
            tmdb_id,
            media_type,
            title,
            year=None,
            rating=None,
            vote_count=None,
            score=None,
            extra=None,
        ) -> None:
            self.tmdb_id = tmdb_id
            self.media_type = media_type
            self.title = title
            self.year = year
            self.rating = rating
            self.vote_count = vote_count
            self.score = score
            self.extra = extra

    pre_resolve_support_module.CandidateShim = CandidateShim

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.build_candidate_decision_payload = lambda **kwargs: kwargs
    decision_result_builder_module = ModuleType("application.usecases.share_resolver.decision_result_builder")
    decision_result_builder_module.build_decision_result = lambda **kwargs: kwargs
    decision_result_builder_module.empty_decision_result = lambda cands_all: {
        "ok_pick": False,
        "picked": None,
        "auto_strength": "weak",
        "cands_all": list(cands_all or []),
        "auto_score": 0.0,
        "auto_cov": 0.0,
        "auto_gap": 0.0,
        "decision": "need_manual_pick",
        "decision_code": "",
        "gated": False,
        "evidence_level": 0,
        "evidence_level_desc": "",
    }
    decision_ports_module = ModuleType("application.usecases.share_resolver.decision_ports")
    decision_ports_module.__file__ = str(DECISION_PORTS_PATH)
    decision_ports_module.__package__ = "application.usecases.share_resolver"
    decision_ports_module._tmdb_matcher = lambda: SimpleNamespace(
        should_auto_pick=_ports_should_auto_pick,
        score_candidate_meta=_ports_score_candidate_meta,
    )
    decision_ports_module.tmdb_detail_safe = _tmdb_detail_safe

    decision_policy_module = ModuleType("application.usecases.share_resolver.decision_policy")
    decision_policy_module.__file__ = str(DECISION_POLICY_PATH)
    decision_policy_module.__package__ = "application.usecases.share_resolver"
    decision_policy_module.SingleCandidateUpgradeResult = SimpleNamespace
    decision_policy_module._COLLISION_TOKENS = set()
    decision_policy_module._episode_aware_fastpass = lambda **_kwargs: False
    decision_policy_module._get_coverage = lambda cand: float((cand or {}).get("coverage") or 0.0)
    decision_policy_module._infer_year_from_title = lambda _title: None
    decision_policy_module._is_collision_risky = lambda _text: (False, 0)
    decision_policy_module._maybe_apply_strong_eq = lambda **_kwargs: False
    decision_policy_module._maybe_enable_weak_single_auto_subscribe = lambda **kwargs: (
        (not kwargs["ok_pick"]) and kwargs["ui_n"] == 1 and kwargs["ev_level"] >= 1
    )

    async def _identity_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs.get("ok_pick", False)

    async def _rescore_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs["cands_all"], kwargs["ok_pick"]

    async def _upgrade_async(**_kwargs):  # type: ignore[no-untyped-def]
        return SimpleNamespace(
            upgraded=False,
            auto_score=0.0,
            auto_cov=0.0,
            auto_gap=0.0,
        )

    decision_policy_module._maybe_fill_top_year_and_repick = _identity_async
    decision_policy_module._maybe_rescore_top_candidates = _rescore_async
    decision_policy_module._mk_scored_candidates = lambda cands_all: cands_all
    decision_policy_module._score_eff = lambda _cand: 0.0
    decision_policy_module._single_candidate_auto_upgrade = _upgrade_async
    decision_policy_module._tmdb_matcher = decision_ports_module._tmdb_matcher
    decision_policy_module.tmdb_detail_safe = _tmdb_detail_safe

    decision_result_module = ModuleType("application.usecases.share_resolver.decision_result")
    decision_result_module.__file__ = str(DECISION_RESULT_PATH)
    decision_result_module.__package__ = "application.usecases.share_resolver"
    decision_result_module._apply_auto_strength_rules = lambda **_kwargs: "weak"
    decision_result_module._apply_evidence_gate = lambda **_kwargs: (False, None, "weak", 0.0, 0.0, 0.0, False)
    decision_result_module._build_auto_pick_context = lambda **kwargs: {
        "selected_hints_count": kwargs["selected_hints_count"],
        "has_main_hint": kwargs["has_main_hint"],
        "require_consensus": False,
        "force_media_type": kwargs["force_mt"],
        "query_title": kwargs["q_title"],
        "query_year": kwargs["q_year"],
        "standard_rate": kwargs["standard_rate"],
        "episode_count": len(kwargs["episode_set"] or []),
        "episode_best_count": len(kwargs["episode_best_files"] or []),
        "episode_dup_count": kwargs["episode_dup_count"],
        "count_mismatch": kwargs["count_mismatch"],
    }
    decision_result_module._build_decision_result = lambda **kwargs: kwargs
    decision_result_module._compute_auto_metrics = lambda **_kwargs: (0.0, 0.0, 0.0, None)
    decision_result_module._empty_decision_result = lambda cands_all: {
        "ok_pick": False,
        "picked": None,
        "auto_strength": "weak",
        "cands_all": list(cands_all or []),
        "auto_score": 0.0,
        "auto_cov": 0.0,
        "auto_gap": 0.0,
        "decision": "need_manual_pick",
        "decision_code": "",
        "gated": False,
        "evidence_level": 0,
        "evidence_level_desc": "",
    }
    decision_result_module._pick_auto_candidate = lambda **_kwargs: None
    decision_result_module._resolve_decision_name = lambda **_kwargs: "need_pick"
    decision_result_module._ui_candidate_count = lambda cands_show_count, cands_all: cands_show_count or len(cands_all or [])

    module = ModuleType("application.usecases.share_resolver.decision_rules")
    module.__file__ = str(DECISION_RULES_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.constants": constants_module,
        "application.usecases.share_resolver.gateways": gateways_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.pre_resolve_support": pre_resolve_support_module,
        "application.usecases.share_resolver.decide": live_decide,
        "application.usecases.share_resolver.decision_policy": decision_policy_module,
        "application.usecases.share_resolver.decision_ports": decision_ports_module,
        "application.usecases.share_resolver.decision_result": decision_result_module,
        "application.usecases.share_resolver.decision_result_builder": decision_result_builder_module,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.decision_rules": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.decide = stale_decide
    resolver_pkg.decision_policy = decision_policy_module
    resolver_pkg.decision_ports = decision_ports_module
    resolver_pkg.decision_result = decision_result_module

    exec(compile(DECISION_PORTS_PATH.read_text(encoding="utf-8"), str(DECISION_PORTS_PATH), "exec"), decision_ports_module.__dict__)
    exec(compile(DECISION_POLICY_PATH.read_text(encoding="utf-8"), str(DECISION_POLICY_PATH), "exec"), decision_policy_module.__dict__)
    exec(compile(DECISION_RESULT_PATH.read_text(encoding="utf-8"), str(DECISION_RESULT_PATH), "exec"), decision_result_module.__dict__)

    exec(compile(DECISION_RULES_PATH.read_text(encoding="utf-8"), str(DECISION_RULES_PATH), "exec"), module.__dict__)
    module._seen = seen  # type: ignore[attr-defined]
    return module


def _load_decide_with_stale_decision_rules_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    gateways_module = ModuleType("application.usecases.share_resolver.gateways")
    gateways_module.tmdb_detail_safe = lambda *_args, **_kwargs: {}

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: SimpleNamespace(should_auto_pick=lambda *_args, **_kwargs: False)

    live_decision_rules = ModuleType("application.usecases.share_resolver.decision_rules")
    marker_run_initial = (3, "movie", {"ctx": "live"}, 1, True, "AUTO_BIND", False, False)
    marker_decide = {"ok_pick": True, "decision": "auto_bind"}

    def _run_initial_decision_rules(**_kwargs):  # type: ignore[no-untyped-def]
        return marker_run_initial

    async def _decide_best_candidate(**_kwargs):  # type: ignore[no-untyped-def]
        return marker_decide

    live_decision_rules.run_initial_decision_rules = _run_initial_decision_rules
    live_decision_rules.decide_best_candidate = _decide_best_candidate
    live_decision_rules._build_auto_pick_context = lambda **kwargs: {"ctx": kwargs["q_title"], "selected": kwargs["selected_hints_count"]}
    live_decision_rules._build_decision_result = lambda **kwargs: {"wrapped": kwargs["decision"], "ok_pick": kwargs["ok_pick"]}
    live_decision_rules._compute_auto_metrics = lambda **kwargs: (
        kwargs["picked"]["tmdb_id"] / 10.0,
        len(kwargs["cands_all"]),
        0.25,
        2024,
    )
    marker_fill_top_year = object()
    marker_rescore = ([{"tmdb_id": 88}], marker_fill_top_year)

    async def _maybe_fill_top_year_and_repick(**_kwargs):  # type: ignore[no-untyped-def]
        return marker_fill_top_year

    async def _maybe_rescore_top_candidates(**_kwargs):  # type: ignore[no-untyped-def]
        return marker_rescore

    live_decision_rules._maybe_fill_top_year_and_repick = _maybe_fill_top_year_and_repick
    live_decision_rules._maybe_rescore_top_candidates = _maybe_rescore_top_candidates
    marker_upgrade = SimpleNamespace(
        upgraded=True,
        auto_score=0.97,
        auto_cov=0.93,
        auto_gap=0.5,
        detail_fetched=True,
    )

    async def _single_candidate_auto_upgrade(**_kwargs):  # type: ignore[no-untyped-def]
        return marker_upgrade

    live_decision_rules._single_candidate_auto_upgrade = _single_candidate_auto_upgrade
    live_decision_rules._episode_aware_fastpass = lambda **kwargs: (kwargs["used_season"] == 1 and kwargs["ev_level"] >= 2 and not kwargs["count_mismatch"])
    live_decision_rules._empty_decision_result = lambda cands_all: {"empty": len(cands_all or [])}
    live_decision_rules._mk_scored_candidates = lambda cands_all: [("scored", len(cands_all or []))]
    live_decision_rules._maybe_apply_strong_eq = lambda **kwargs: (kwargs["ev_level"] >= 2 and kwargs["ui_n"] == 1 and bool(kwargs["cands_all"]))
    live_decision_rules._maybe_enable_weak_single_auto_subscribe = lambda **kwargs: (
        (not kwargs["ok_pick"]) and kwargs["ui_n"] == 1 and kwargs["ev_level"] >= 1
    )
    live_decision_rules._pick_auto_candidate = lambda **kwargs: {"picked": len(kwargs["cands_all"]), "ok_pick": kwargs["ok_pick"]}
    live_decision_rules._ui_candidate_count = lambda cands_show_count, cands_all: 99 if cands_show_count is None else cands_show_count + len(cands_all or [])
    live_decision_rules._apply_auto_strength_rules = lambda **kwargs: f"strength::{kwargs['ok_pick']}::{kwargs['strong_eq']}"
    live_decision_rules._apply_evidence_gate = lambda **kwargs: (
        kwargs["ok_pick"],
        kwargs["picked"],
        kwargs["auto_strength"],
        kwargs["auto_score"],
        kwargs["auto_cov"],
        kwargs["auto_gap"],
        kwargs["strong_eq"],
    )
    live_decision_rules._resolve_decision_name = lambda **kwargs: f"decision::{kwargs['auto_strength']}::{kwargs['ui_n']}"

    decision_policy_module = ModuleType("application.usecases.share_resolver.decision_policy")
    decision_policy_module._tmdb_matcher = lambda: SimpleNamespace(
        should_auto_pick=lambda *_args, **_kwargs: False,
        score_candidate_meta=lambda *_args, **_kwargs: (0.0, 0.0, None),
    )
    decision_policy_module.tmdb_detail_safe = gateways_module.tmdb_detail_safe

    stale_decision_rules = ModuleType("stale_decision_rules")
    stale_decision_rules.run_initial_decision_rules = _raise_stale("decision_rules.run_initial_decision_rules")
    stale_decision_rules.decide_best_candidate = _raise_stale("decision_rules.decide_best_candidate")

    module = ModuleType("application.usecases.share_resolver.decide")
    module.__file__ = str(DECIDE_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.constants": _constants_module(),
        "application.usecases.share_resolver.gateways": gateways_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.decision_policy": decision_policy_module,
        "application.usecases.share_resolver.decision_rules": live_decision_rules,
        "application.usecases.share_resolver.decide": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.decision_rules = stale_decision_rules
    resolver_pkg.decision_policy = decision_policy_module

    exec(compile(DECIDE_PATH.read_text(encoding="utf-8"), str(DECIDE_PATH), "exec"), module.__dict__)
    module._marker_run_initial = marker_run_initial  # type: ignore[attr-defined]
    module._marker_decide = marker_decide  # type: ignore[attr-defined]
    module._marker_fill_top_year = marker_fill_top_year  # type: ignore[attr-defined]
    module._marker_rescore = marker_rescore  # type: ignore[attr-defined]
    module._marker_upgrade = marker_upgrade  # type: ignore[attr-defined]
    return module


def test_decision_rules_use_live_ports_access_without_hitting_decide_alias(monkeypatch) -> None:
    module = _load_decision_rules_with_stale_decide_alias(monkeypatch)

    result = module.run_initial_decision_rules(
        cands_all=[{"tmdb_id": 1, "score": 0.91}],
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
        standard_rate=0.0,
        episode_set=[],
        episode_best_files=[],
        episode_dup_count=0,
        count_mismatch=False,
    )

    assert result[0] == 3
    assert result[1] == "movie"
    assert result[2] == {
        "selected_hints_count": 1,
        "has_main_hint": True,
        "require_consensus": False,
        "force_media_type": "movie",
        "query_title": "Dune",
        "query_year": 2024,
        "standard_rate": 0.0,
        "episode_count": 0,
        "episode_best_count": 0,
        "episode_dup_count": 0,
        "count_mismatch": False,
    }
    assert result[3:] == (1, True, "AUTO_SUBSCRIBE_WEAK_SINGLE", False, True)
    assert module._seen == ["ports_access.should_auto_pick"]  # type: ignore[attr-defined]


def test_decide_wrappers_use_direct_live_decision_rules_submodule(monkeypatch) -> None:
    module = _load_decide_with_stale_decision_rules_alias(monkeypatch)

    run_initial = module._run_initial_decision_rules(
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
        standard_rate=0.0,
        episode_set=[],
        episode_best_files=[],
        episode_dup_count=0,
        count_mismatch=False,
    )
    impl_result = asyncio.run(
        module._decide_best_candidate_impl(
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
        )
    )
    public_result = asyncio.run(
        module.decide_best_candidate(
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
        )
    )

    assert run_initial == module._marker_run_initial  # type: ignore[attr-defined]
    assert impl_result == module._marker_decide  # type: ignore[attr-defined]
    assert public_result == module._marker_decide  # type: ignore[attr-defined]


def test_decision_rules_async_helpers_use_live_local_submodule_before_stale_decide_alias(monkeypatch) -> None:
    module = _load_decision_rules_with_stale_decide_alias(monkeypatch)
    decision_policy = importlib.import_module("application.usecases.share_resolver.decision_policy")

    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_SCORE", 0.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MAX_GAP", 1.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_COVERAGE", 0.0)

    seen = module._seen  # type: ignore[attr-defined]

    def _should_auto_pick(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.should_auto_pick")
        return True

    def _score_candidate_meta(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.score_candidate_meta")
        return 0.95, 0.85, None

    monkeypatch.setattr(
        module,
        "_tmdb_matcher",
        lambda: SimpleNamespace(
            should_auto_pick=_should_auto_pick,
            score_candidate_meta=_score_candidate_meta,
        ),
    )

    monkeypatch.setattr(
        module,
        "_run_initial_decision_rules",
        lambda **_kwargs: (3, "movie", {"ctx": "live"}, 2, True, "AUTO_BIND_STRONG_EQ", True, False),
    )
    monkeypatch.setattr(
        module,
        "_pick_auto_candidate",
        lambda **kwargs: {
            "tmdb_id": kwargs["cands_all"][0]["tmdb_id"],
            "title": kwargs["cands_all"][0].get("title"),
            "year": kwargs["cands_all"][0].get("year"),
            "media_type": kwargs["cands_all"][0].get("media_type"),
            "score": kwargs["cands_all"][0].get("score", 0.0),
            "coverage": kwargs["cands_all"][0].get("coverage", 0.0),
            "gap": 0.1,
        },
    )
    monkeypatch.setattr(module, "_compute_auto_metrics", lambda **_kwargs: (0.95, 0.85, 0.1, 2024))
    monkeypatch.setattr(module, "_apply_auto_strength_rules", lambda **_kwargs: "medium")
    monkeypatch.setattr(
        module,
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
    monkeypatch.setattr(module, "_resolve_decision_name", lambda **_kwargs: "auto_bind")
    monkeypatch.setattr(module, "_build_decision_result", lambda **kwargs: kwargs)

    result = asyncio.run(
        module.decide_best_candidate(
            cands_all=[
                {"tmdb_id": 42, "title": "Dune", "score": 0.91, "coverage": 0.71, "media_type": "movie"},
                {"tmdb_id": 43, "title": "Dune: Part Two", "score": 0.89, "coverage": 0.69, "media_type": "movie"},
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
            evidence_level_desc="L3",
        )
    )

    assert result["ok_pick"] is True
    assert result["decision"] == "auto_bind"
    assert result["picked"]["tmdb_id"] == 42
    assert seen == [
        "ports_access.should_auto_pick",
        "ports_access.score_candidate_meta",
        "ports_access.score_candidate_meta",
        "ports_access.should_auto_pick",
    ]


def test_decision_rules_single_candidate_upgrade_uses_live_local_submodule_before_stale_decide_alias(monkeypatch) -> None:
    module = _load_decision_rules_with_stale_decide_alias(monkeypatch)

    monkeypatch.setattr(
        module,
        "_run_initial_decision_rules",
        lambda **_kwargs: (3, "movie", {"ctx": "live"}, 1, True, "", False, False),
    )
    monkeypatch.setattr(
        module,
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
    monkeypatch.setattr(module, "_compute_auto_metrics", lambda **_kwargs: (0.2, 0.1, 0.0, 2024))
    monkeypatch.setattr(module, "_apply_auto_strength_rules", lambda **_kwargs: "weak")
    monkeypatch.setattr(
        module,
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
    monkeypatch.setattr(module, "_resolve_decision_name", lambda **kwargs: "auto_bind" if kwargs["auto_strength"] == "strong" else "need_manual_pick")
    monkeypatch.setattr(module, "_build_decision_result", lambda **kwargs: kwargs)
    monkeypatch.setattr(
        module,
        "_tmdb_matcher",
        lambda: SimpleNamespace(
            should_auto_pick=lambda *_args, **_kwargs: module._seen.append("ports_access.should_auto_pick") or False,  # type: ignore[attr-defined]
            score_candidate_meta=lambda *_args, **_kwargs: module._seen.append("ports_access.score_candidate_meta") or (0.95, 0.85, None),  # type: ignore[attr-defined]
        ),
    )
    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "media_type": "movie",
            "title": "Dune",
            "year": 2024,
            "rating": 8.5,
            "vote_count": 1000,
        }

    monkeypatch.setattr(module, "tmdb_detail_safe", _tmdb_detail_safe)

    result = asyncio.run(
        module.decide_best_candidate(
            cands_all=[{"tmdb_id": 42, "title": "Dune", "score": 0.2, "coverage": 0.1, "media_type": "movie"}],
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

    assert result["auto_strength"] == "weak"
    assert result["decision"] == "need_manual_pick"
    assert result["auto_score"] == 0.95
    assert result["auto_cov"] == 0.85
    assert result["picked"]["year"] == 2024
    assert result["cands_all"][0]["_details_checked"] is True
    assert module._seen == [  # type: ignore[attr-defined]
        "ports_access.should_auto_pick",
        "ports_access.score_candidate_meta",
    ]


def test_decide_private_helper_wrappers_use_live_decision_rules_submodule(monkeypatch) -> None:
    module = _load_decide_with_stale_decision_rules_alias(monkeypatch)

    ctx = module._build_auto_pick_context(
        q_title="Dune",
        used_title="沙丘",
        q_year=2024,
        force_mt="movie",
        selected_hints_count=2,
        has_main_hint=True,
        standard_rate=0.7,
        episode_set=[1, 2],
        episode_best_files=[{"episode": 1}],
        episode_dup_count=0,
        count_mismatch=False,
    )
    empty = module._empty_decision_result([{"tmdb_id": 1}])
    picked = module._pick_auto_candidate(ok_pick=True, cands_all=[{"tmdb_id": 1}, {"tmdb_id": 2}])
    ui_n = module._ui_candidate_count(None, [{"tmdb_id": 1}])
    wrapped = module._build_decision_result(
        ok_pick=True,
        picked={"tmdb_id": 1},
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO",
        cands_all=[{"tmdb_id": 1}],
        auto_score=0.9,
        auto_cov=0.8,
        auto_gap=0.2,
        gated=False,
        evidence_level=3,
        evidence_level_desc="L3",
    )
    strength = module._apply_auto_strength_rules(
        ok_pick=True,
        strong_eq=False,
        weak_single_auto_sub=False,
        cands_all=[{"tmdb_id": 1}],
        q_title="Dune",
        used_title="Dune",
        q_year=2024,
        auto_year=2024,
        force_mt="movie",
        picked={"tmdb_id": 1, "media_type": "movie"},
        auto_gap=0.2,
    )
    gated = module._apply_evidence_gate(
        ok_pick=True,
        picked={"tmdb_id": 1},
        auto_strength="medium",
        auto_score=0.9,
        auto_cov=0.8,
        auto_gap=0.2,
        evidence_level=3,
        strong_eq=False,
        cands_all=[{"tmdb_id": 1}],
    )
    decision = module._resolve_decision_name(
        ok_pick=True,
        picked={"tmdb_id": 1},
        auto_strength="medium",
        ui_n=1,
    )
    strong_eq = module._maybe_apply_strong_eq(
        cands_all=[{"tmdb_id": 1, "score": 0.91}],
        ev_level=3,
        ui_n=1,
        q_year=2024,
        used_year=2024,
        used_mt="movie",
        force_mt="movie",
        used_season=None,
    )
    weak_single = module._maybe_enable_weak_single_auto_subscribe(
        ok_pick=False,
        ui_n=1,
        cands_all=[{"tmdb_id": 1, "score": 0.91}],
        ev_level=1,
    )
    metrics = module._compute_auto_metrics(
        picked={"tmdb_id": 7},
        cands_all=[{"tmdb_id": 7}],
    )
    fastpass = module._episode_aware_fastpass(
        cands_all=[{"tmdb_id": 1, "score": 0.91}],
        used_season=1,
        ev_level=2,
        count_mismatch=False,
        standard_rate=0.8,
        episode_set=[1, 2],
        episode_best_files=[{"episode": 1}],
    )
    scored = module._mk_scored_candidates([{"tmdb_id": 1}, {"tmdb_id": 2}])
    fill_top_year = asyncio.run(
        module._maybe_fill_top_year_and_repick(
            ok_pick=True,
            q_year=2024,
            cands_all=[{"tmdb_id": 1}],
            ctx={"ctx": "live"},
        )
    )
    rescored = asyncio.run(
        module._maybe_rescore_top_candidates(
            cands_all=[{"tmdb_id": 1}, {"tmdb_id": 2}],
            q_title="Dune",
            q_year=2024,
            ctx={"ctx": "live"},
            ok_pick=True,
        )
    )
    upgraded = asyncio.run(
        module._single_candidate_auto_upgrade(
            picked={"tmdb_id": 1, "media_type": "movie"},
            cands_all=[{"tmdb_id": 1}],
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

    assert ctx == {"ctx": "Dune", "selected": 2}
    assert empty == {"empty": 1}
    assert picked == {"picked": 2, "ok_pick": True}
    assert ui_n == 99
    assert wrapped == {"wrapped": "auto_bind", "ok_pick": True}
    assert strength == "strength::True::False"
    assert gated == (True, {"tmdb_id": 1}, "medium", 0.9, 0.8, 0.2, False)
    assert decision == "decision::medium::1"
    assert strong_eq is True
    assert weak_single is True
    assert metrics == (0.7, 1, 0.25, 2024)
    assert fastpass is True
    assert scored == [("scored", 2)]
    assert fill_top_year is module._marker_fill_top_year  # type: ignore[attr-defined]
    assert rescored == module._marker_rescore  # type: ignore[attr-defined]
    assert upgraded == module._marker_upgrade  # type: ignore[attr-defined]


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
