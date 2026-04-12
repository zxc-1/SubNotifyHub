from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
DECISION_RULES_PATH = ROOT / "application/usecases/share_resolver/decision_rules.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_decision_rules_with_live_ports_access(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    live_ports_access = ModuleType("application.usecases.share_resolver.ports_access")
    live_ports_access.tmdb = lambda: SimpleNamespace(should_auto_pick=lambda *_args, **_kwargs: seen.append("ports_access") or False)

    live_decide = ModuleType("application.usecases.share_resolver.decide")
    live_decide.tmdb = lambda: SimpleNamespace(should_auto_pick=lambda *_args, **_kwargs: seen.append("decide") or False)
    live_decide._apply_auto_strength_rules = lambda **_kwargs: "weak"
    live_decide._apply_evidence_gate = lambda **_kwargs: (False, None, "weak", 0.0, 0.0, 0.0, False)
    live_decide._build_auto_pick_context = lambda **_kwargs: {"ctx": "live"}
    live_decide._build_decision_result = lambda **kwargs: kwargs
    live_decide._compute_auto_metrics = lambda **_kwargs: (0.0, 0.0, 0.0, None)
    live_decide._empty_decision_result = lambda _cands_all: {"ok_pick": False}
    live_decide._episode_aware_fastpass = lambda **_kwargs: False
    live_decide._maybe_apply_strong_eq = lambda **_kwargs: False
    live_decide._maybe_enable_weak_single_auto_subscribe = lambda **_kwargs: False

    async def _identity_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs.get("ok_pick", False)

    live_decide._maybe_fill_top_year_and_repick = _identity_async

    async def _rescore_async(**kwargs):  # type: ignore[no-untyped-def]
        return kwargs["cands_all"], kwargs["ok_pick"]

    live_decide._maybe_rescore_top_candidates = _rescore_async
    live_decide._mk_scored_candidates = lambda cands_all: cands_all
    live_decide._pick_auto_candidate = lambda **_kwargs: None
    live_decide._resolve_decision_name = lambda **_kwargs: "need_pick"

    async def _upgrade_async(**_kwargs):  # type: ignore[no-untyped-def]
        return SimpleNamespace(
            upgraded=False,
            auto_score=0.0,
            auto_cov=0.0,
            auto_gap=0.0,
        )

    live_decide._single_candidate_auto_upgrade = _upgrade_async
    live_decide._ui_candidate_count = lambda cands_show_count, cands_all: cands_show_count or len(cands_all or [])
    live_decide.logger = SimpleNamespace(detail=lambda *_args, **_kwargs: None)

    constants_module = ModuleType("application.usecases.share_resolver.constants")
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
        setattr(constants_module, name, 0)

    pre_resolve_support_module = ModuleType("application.usecases.share_resolver.pre_resolve_support")
    gateways_module = ModuleType("application.usecases.share_resolver.gateways")

    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    gateways_module.tmdb_detail_safe = _tmdb_detail_safe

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

    module = ModuleType("application.usecases.share_resolver.decision_rules")
    module.__file__ = str(DECISION_RULES_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.constants": constants_module,
        "application.usecases.share_resolver.gateways": gateways_module,
        "application.usecases.share_resolver.ports_access": live_ports_access,
        "application.usecases.share_resolver.pre_resolve_support": pre_resolve_support_module,
        "application.usecases.share_resolver.decide": live_decide,
        "application.usecases.share_resolver.decision_result_builder": decision_result_builder_module,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.decision_rules": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(DECISION_RULES_PATH.read_text(encoding="utf-8"), str(DECISION_RULES_PATH), "exec"), module.__dict__)
    module._seen = seen  # type: ignore[attr-defined]
    module._live_ports_access = live_ports_access  # type: ignore[attr-defined]
    return module


def test_decision_rules_prefer_live_ports_access_provider(monkeypatch) -> None:
    module = _load_decision_rules_with_live_ports_access(monkeypatch)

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

    assert result == (
        3,
        "movie",
        {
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
        },
        1,
        True,
        "AUTO_SUBSCRIBE_WEAK_SINGLE",
        False,
        True,
    )
    assert module._seen == ["ports_access"]  # type: ignore[attr-defined]


def test_decision_rules_do_not_fall_back_to_decide_tmdb_when_ports_access_fails(monkeypatch) -> None:
    module = _load_decision_rules_with_live_ports_access(monkeypatch)

    def _boom():  # type: ignore[no-untyped-def]
        raise RuntimeError("ports_access down")

    module._live_ports_access.tmdb = _boom  # type: ignore[attr-defined]

    with pytest.raises(RuntimeError, match="ports_access down"):
        module.run_initial_decision_rules(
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

    assert module._seen == []  # type: ignore[attr-defined]


def test_decision_rules_source_uses_ports_access_only_for_tmdb_matcher() -> None:
    source = DECISION_RULES_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.ports_access")' in source
    assert 'import_module("application.usecases.share_resolver.decide")' not in source
    assert "from .decision_result_builder import (" in source
