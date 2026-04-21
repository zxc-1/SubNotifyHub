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


def _load_decision_rules_with_live_decision_ports(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    live_decision_ports = ModuleType("application.usecases.share_resolver.decision_ports")
    live_decision_ports._tmdb_matcher = lambda: SimpleNamespace(
        should_auto_pick=lambda *_args, **_kwargs: seen.append("decision_ports") or False
    )
    async def _tmdb_detail_safe(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {}

    live_decision_ports.tmdb_detail_safe = _tmdb_detail_safe

    live_decide = ModuleType("application.usecases.share_resolver.decide")
    live_decide.tmdb = lambda: SimpleNamespace(should_auto_pick=lambda *_args, **_kwargs: seen.append("decide") or False)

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

    decision_result_module = ModuleType("application.usecases.share_resolver.decision_result")
    decision_result_module._apply_auto_strength_rules = lambda **_kwargs: "weak"
    decision_result_module._apply_evidence_gate = lambda **_kwargs: (False, None, "weak", 0.0, 0.0, 0.0, False)
    decision_result_module._build_auto_pick_context = lambda **_kwargs: {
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
    decision_result_module._build_decision_result = lambda **kwargs: kwargs
    decision_result_module._compute_auto_metrics = lambda **_kwargs: (0.0, 0.0, 0.0, None)
    decision_result_module._empty_decision_result = lambda _cands_all: {"ok_pick": False}
    decision_result_module._pick_auto_candidate = lambda **_kwargs: None
    decision_result_module._resolve_decision_name = lambda **_kwargs: "need_pick"
    decision_result_module._ui_candidate_count = lambda cands_show_count, cands_all: cands_show_count or len(cands_all or [])

    decision_policy_module = ModuleType("application.usecases.share_resolver.decision_policy")
    decision_policy_module._COLLISION_TOKENS = {"dune"}
    decision_policy_module._episode_aware_fastpass = lambda **_kwargs: False
    decision_policy_module._get_coverage = lambda d: float((d or {}).get("coverage") or 0.0)
    decision_policy_module._infer_year_from_title = lambda _title: None
    decision_policy_module._is_collision_risky = lambda _title: (False, 1)
    decision_policy_module._maybe_apply_strong_eq = lambda **_kwargs: False
    decision_policy_module._maybe_enable_weak_single_auto_subscribe = lambda **_kwargs: True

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
    decision_policy_module._score_eff = lambda d: float((d or {}).get("score") or 0.0)
    decision_policy_module._single_candidate_auto_upgrade = _upgrade_async

    class SingleCandidateUpgradeResult:  # type: ignore[no-redef]
        def __init__(
            self,
            *,
            upgraded: bool,
            auto_score: float,
            auto_cov: float,
            auto_gap: float,
            detail_fetched: bool = False,
        ) -> None:
            self.upgraded = upgraded
            self.auto_score = auto_score
            self.auto_cov = auto_cov
            self.auto_gap = auto_gap
            self.detail_fetched = detail_fetched

    decision_policy_module.SingleCandidateUpgradeResult = SingleCandidateUpgradeResult

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.build_candidate_decision_payload = lambda **kwargs: kwargs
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

    module = ModuleType("application.usecases.share_resolver.decision_rules")
    module.__file__ = str(DECISION_RULES_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.constants": constants_module,
        "application.usecases.share_resolver.decision_policy": decision_policy_module,
        "application.usecases.share_resolver.decision_ports": live_decision_ports,
        "application.usecases.share_resolver.decision_result": decision_result_module,
        "application.usecases.share_resolver.decide": live_decide,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.decision_rules": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(DECISION_RULES_PATH.read_text(encoding="utf-8"), str(DECISION_RULES_PATH), "exec"), module.__dict__)
    module._seen = seen  # type: ignore[attr-defined]
    module._live_decision_ports = live_decision_ports  # type: ignore[attr-defined]
    return module


def test_decision_rules_prefer_live_decision_ports_provider(monkeypatch) -> None:
    module = _load_decision_rules_with_live_decision_ports(monkeypatch)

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
    assert module._seen == ["decision_ports"]  # type: ignore[attr-defined]


def test_decision_rules_do_not_fall_back_to_decide_tmdb_when_decision_ports_fails(monkeypatch) -> None:
    module = _load_decision_rules_with_live_decision_ports(monkeypatch)

    def _boom():  # type: ignore[no-untyped-def]
        raise RuntimeError("decision_ports down")

    monkeypatch.setattr(module, "_tmdb_matcher", _boom)

    with pytest.raises(RuntimeError, match="decision_ports down"):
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

    assert "import_module(" not in source
    assert "from .decision_policy import (" in source
    assert "from .decision_ports import _tmdb_matcher" in source
    assert "from .decision_result import (" in source
    assert "from .ports_access import" not in source
