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


_STALE_DECIDE_EXPORTS = [
    "_apply_auto_strength_rules",
    "_apply_evidence_gate",
    "_build_auto_pick_context",
    "_build_decision_result",
    "_compute_auto_metrics",
    "_empty_decision_result",
    "_episode_aware_fastpass",
    "_maybe_apply_strong_eq",
    "_maybe_enable_weak_single_auto_subscribe",
    "_maybe_fill_top_year_and_repick",
    "_maybe_rescore_top_candidates",
    "_mk_scored_candidates",
    "_pick_auto_candidate",
    "_resolve_decision_name",
    "_single_candidate_auto_upgrade",
    "_ui_candidate_count",
]


class _CandidateShim:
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


async def _decision_ports_tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
    return {
        "media_type": "movie",
        "title": "Dune",
        "year": 2024,
        "rating": 8.5,
        "vote_count": 1000,
    }


async def _decision_policy_identity_async(**kwargs):  # type: ignore[no-untyped-def]
    return kwargs.get("ok_pick", False)


async def _decision_policy_rescore_async(**kwargs):  # type: ignore[no-untyped-def]
    return kwargs["cands_all"], kwargs["ok_pick"]


async def _decision_policy_upgrade_async(**_kwargs):  # type: ignore[no-untyped-def]
    return SimpleNamespace(
        upgraded=False,
        auto_score=0.0,
        auto_cov=0.0,
        auto_gap=0.0,
    )


def _empty_decision_result_payload(cands_all) -> dict[str, object]:
    return {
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


def _make_ports_access_module(seen: list[str]) -> tuple[ModuleType, object, object]:
    module = ModuleType("application.usecases.share_resolver.ports_access")

    def _ports_should_auto_pick(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.should_auto_pick")
        return False

    def _ports_score_candidate_meta(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("ports_access.score_candidate_meta")
        return 0.95, 0.85, None

    module.tmdb = lambda: SimpleNamespace(
        should_auto_pick=_ports_should_auto_pick,
        score_candidate_meta=_ports_score_candidate_meta,
    )
    return module, _ports_should_auto_pick, _ports_score_candidate_meta


def _make_gateways_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.gateways")
    module.tmdb_detail_safe = _decision_ports_tmdb_detail_safe
    return module


def _make_live_decide_module(seen: list[str]) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.decide")

    def _should_auto_pick(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("decide.tmdb.should_auto_pick")
        return False

    def _score_candidate_meta(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        seen.append("decide.tmdb.score_candidate_meta")
        return 0.91, 0.81, None

    module.tmdb = lambda: SimpleNamespace(
        should_auto_pick=_should_auto_pick,
        score_candidate_meta=_score_candidate_meta,
    )
    for attr in _STALE_DECIDE_EXPORTS:
        setattr(module, attr, _raise_stale(f"decide.{attr}"))
    module.logger = SimpleNamespace(detail=lambda *_args, **_kwargs: None)
    return module


def _make_pre_resolve_support_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.pre_resolve_support")
    module.CandidateShim = _CandidateShim
    return module


def _make_flow_types_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.flow_types")
    module.build_candidate_decision_payload = lambda **kwargs: kwargs
    return module


def _make_decision_result_builder_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.decision_result_builder")
    module.build_decision_result = lambda **kwargs: kwargs
    module.empty_decision_result = _empty_decision_result_payload
    return module


def _make_decision_ports_module(ports_should_auto_pick, ports_score_candidate_meta) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.decision_ports")
    module.__file__ = str(DECISION_PORTS_PATH)
    module.__package__ = "application.usecases.share_resolver"
    module._tmdb_matcher = lambda: SimpleNamespace(
        should_auto_pick=ports_should_auto_pick,
        score_candidate_meta=ports_score_candidate_meta,
    )
    module.tmdb_detail_safe = _decision_ports_tmdb_detail_safe
    return module


def _make_decision_policy_module(decision_ports_module: ModuleType) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.decision_policy")
    module.__file__ = str(DECISION_POLICY_PATH)
    module.__package__ = "application.usecases.share_resolver"
    module.SingleCandidateUpgradeResult = SimpleNamespace
    module._COLLISION_TOKENS = set()
    module._episode_aware_fastpass = lambda **_kwargs: False
    module._get_coverage = lambda cand: float((cand or {}).get("coverage") or 0.0)
    module._infer_year_from_title = lambda _title: None
    module._is_collision_risky = lambda _text: (False, 0)
    module._maybe_apply_strong_eq = lambda **_kwargs: False
    module._maybe_enable_weak_single_auto_subscribe = lambda **kwargs: (not kwargs["ok_pick"]) and kwargs["ui_n"] == 1 and kwargs["ev_level"] >= 1
    module._maybe_fill_top_year_and_repick = _decision_policy_identity_async
    module._maybe_rescore_top_candidates = _decision_policy_rescore_async
    module._mk_scored_candidates = lambda cands_all: cands_all
    module._score_eff = lambda _cand: 0.0
    module._single_candidate_auto_upgrade = _decision_policy_upgrade_async
    module._tmdb_matcher = decision_ports_module._tmdb_matcher
    module.tmdb_detail_safe = _decision_ports_tmdb_detail_safe
    return module


def _make_decision_result_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.decision_result")
    module.__file__ = str(DECISION_RESULT_PATH)
    module.__package__ = "application.usecases.share_resolver"
    module._apply_auto_strength_rules = lambda **_kwargs: "weak"
    module._apply_evidence_gate = lambda **_kwargs: (False, None, "weak", 0.0, 0.0, 0.0, False)
    module._build_auto_pick_context = lambda **kwargs: {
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
    module._build_decision_result = lambda **kwargs: kwargs
    module._compute_auto_metrics = lambda **_kwargs: (0.0, 0.0, 0.0, None)
    module._empty_decision_result = _empty_decision_result_payload
    module._pick_auto_candidate = lambda **_kwargs: None
    module._resolve_decision_name = lambda **_kwargs: "need_pick"
    module._ui_candidate_count = lambda cands_show_count, cands_all: cands_show_count or len(cands_all or [])
    return module


def _load_decision_rules_with_stale_decide_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    ports_access_module, ports_should_auto_pick, ports_score_candidate_meta = _make_ports_access_module(seen)
    gateways_module = _make_gateways_module()
    live_decide = _make_live_decide_module(seen)

    stale_decide = ModuleType("stale_decide")
    stale_decide.tmdb = _raise_stale("decide.tmdb")

    constants_module = _constants_module()
    pre_resolve_support_module = _make_pre_resolve_support_module()
    flow_types_module = _make_flow_types_module()
    decision_result_builder_module = _make_decision_result_builder_module()
    decision_ports_module = _make_decision_ports_module(ports_should_auto_pick, ports_score_candidate_meta)
    decision_policy_module = _make_decision_policy_module(decision_ports_module)
    decision_result_module = _make_decision_result_module()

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
    live_decision_rules._episode_aware_fastpass = lambda **kwargs: kwargs["used_season"] == 1 and kwargs["ev_level"] >= 2 and not kwargs["count_mismatch"]
    live_decision_rules._empty_decision_result = lambda cands_all: {"empty": len(cands_all or [])}
    live_decision_rules._mk_scored_candidates = lambda cands_all: [("scored", len(cands_all or []))]
    live_decision_rules._maybe_apply_strong_eq = lambda **kwargs: kwargs["ev_level"] >= 2 and kwargs["ui_n"] == 1 and bool(kwargs["cands_all"])
    live_decision_rules._maybe_enable_weak_single_auto_subscribe = lambda **kwargs: (not kwargs["ok_pick"]) and kwargs["ui_n"] == 1 and kwargs["ev_level"] >= 1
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


def test_rescore_top_candidates_updates_fused_score_before_sorting_and_repick(monkeypatch) -> None:
    from application.usecases.share_resolver import decision_policy

    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_SCORE", 0.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MAX_GAP", 1.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_COVERAGE", 0.0)

    class _Matcher:
        def score_candidate_meta(self, _q_title, _q_year, candidate):  # type: ignore[no-untyped-def]
            if candidate.tmdb_id == 2:
                return 0.96, 0.91, None
            return 0.72, 0.65, None

        def should_auto_pick(self, scored_candidates, *, ctx):  # type: ignore[no-untyped-def]
            return scored_candidates[0][0].tmdb_id == 2 and scored_candidates[0][1] == 0.96

    async def _detail_fetcher(tmdb_id, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "tmdb_id": tmdb_id,
            "media_type": "movie",
            "title": "Dune" if tmdb_id == 1 else "Dune: Part Two",
            "year": 2024,
            "rating": 8.0,
            "vote_count": 1000,
        }

    cands_all = [
        {"tmdb_id": 1, "title": "Dune", "media_type": "movie", "score": 0.71, "coverage": 0.6, "_fused_score": 0.91},
        {"tmdb_id": 2, "title": "Dune: Part Two", "media_type": "movie", "score": 0.7, "coverage": 0.6, "_fused_score": 0.89},
    ]

    rescored, ok_pick = asyncio.run(
        decision_policy._maybe_rescore_top_candidates(
            cands_all=cands_all,
            q_title="Dune: Part Two",
            q_year=2024,
            ctx={"ctx": "test"},
            ok_pick=False,
            tmdb_matcher_factory=lambda: _Matcher(),
            tmdb_detail_fetcher=_detail_fetcher,
        )
    )

    assert ok_pick is True
    assert rescored[0]["tmdb_id"] == 2
    assert rescored[0]["score"] == 0.96
    assert rescored[0]["_fused_score"] == 0.96


def test_rescore_top_candidates_treats_invalid_detail_rating_vote_count_as_zero(monkeypatch) -> None:
    from application.usecases.share_resolver import decision_policy

    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_SCORE", 0.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MAX_GAP", 1.0)
    monkeypatch.setattr(decision_policy, "DECIDE_RESCORE_MIN_COVERAGE", 0.0)

    seen: list[tuple[int, float, int]] = []

    class _Matcher:
        def score_candidate_meta(self, _q_title, _q_year, candidate):  # type: ignore[no-untyped-def]
            seen.append((candidate.tmdb_id, candidate.rating, candidate.vote_count))
            if candidate.tmdb_id == 2:
                return 0.96, 0.91, None
            return 0.72, 0.65, None

        def should_auto_pick(self, scored_candidates, *, ctx):  # type: ignore[no-untyped-def]
            return scored_candidates[0][0].tmdb_id == 2 and scored_candidates[0][1] == 0.96

    async def _detail_fetcher(tmdb_id, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "tmdb_id": tmdb_id,
            "media_type": "movie",
            "title": "Dune" if tmdb_id == 1 else "Dune: Part Two",
            "year": 2024,
            "rating": "bad-rating",
            "vote_count": "bad-votes",
        }

    cands_all = [
        {"tmdb_id": 1, "title": "Dune", "media_type": "movie", "score": 0.71, "coverage": 0.6},
        {"tmdb_id": 2, "title": "Dune: Part Two", "media_type": "movie", "score": 0.7, "coverage": 0.6},
    ]

    rescored, ok_pick = asyncio.run(
        decision_policy._maybe_rescore_top_candidates(
            cands_all=cands_all,
            q_title="Dune: Part Two",
            q_year=2024,
            ctx={"ctx": "test"},
            ok_pick=False,
            tmdb_matcher_factory=lambda: _Matcher(),
            tmdb_detail_fetcher=_detail_fetcher,
        )
    )

    assert seen == [(1, 0.0, 0), (2, 0.0, 0)]
    assert ok_pick is True
    assert rescored[0]["tmdb_id"] == 2
    assert rescored[0]["score"] == 0.96


def test_mk_scored_candidates_treats_invalid_coverage_as_zero() -> None:
    from application.usecases.share_resolver import decision_policy

    scored = decision_policy._mk_scored_candidates(
        [
            {
                "tmdb_id": 42,
                "title": "Dune",
                "media_type": "movie",
                "coverage": "not-a-number",
                "score": 0.7,
            }
        ]
    )

    candidate, score = scored[0]
    assert candidate.tmdb_id == 42
    assert score == 0.7
    assert candidate.extra["_match"]["coverage"] == 0.0


def test_compute_auto_metrics_treats_invalid_numeric_fields_as_zero() -> None:
    from application.usecases.share_resolver import decision_result

    auto_score, auto_cov, auto_gap, auto_year = decision_result._compute_auto_metrics(
        picked={
            "score": "not-a-number",
            "coverage": "bad-coverage",
            "gap": "bad-gap",
            "year": "bad-year",
            "title": "Dune",
        },
        cands_all=[
            {"score": "bad-top-score"},
            {"score": "bad-second-score"},
        ],
    )

    assert auto_score == 0.0
    assert auto_cov == 0.0
    assert auto_gap == 0.0
    assert auto_year is None
