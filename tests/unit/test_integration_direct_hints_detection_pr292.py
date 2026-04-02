from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/integration_support.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_integration_support_with_live_hints_detection(monkeypatch) -> tuple[ModuleType, list[tuple[str, list[str]]]]:
    sys_modules = __import__("sys").modules
    seen: list[tuple[str, list[str]]] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    autopick_module = ModuleType("application.usecases.share_resolver.autopick")
    autopick_module.build_autopick_context_from_dict = lambda payload: SimpleNamespace(to_dict=lambda: dict(payload))

    evidence_level_module = ModuleType("application.usecases.share_resolver.evidence_level")
    evidence_level_module.compute_evidence_level = lambda **_kwargs: (1, "L1")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.hint_pack_state_from_payload = lambda payload: SimpleNamespace(
        hints_main=list(payload.get("hints_main") or []),
        hints_msg=list(payload.get("hints_msg") or []),
        q_title=payload.get("q_title"),
        q_year=payload.get("q_year"),
        share_title=payload.get("share_title", ""),
        filename=payload.get("filename", ""),
        standard_rate=float(payload.get("standard_rate", 0.0) or 0.0),
        episode_set=list(payload.get("episode_set") or []),
        count_mismatch=bool(payload.get("count_mismatch")),
        video_samples=list(payload.get("video_samples") or []),
    )

    observability_module = ModuleType("application.usecases.share_resolver.observability")
    observability_module.DecisionTrace = lambda: SimpleNamespace(
        append=lambda *_args, **_kwargs: None,
        start_stage=lambda *_args, **_kwargs: None,
        complete_stage=lambda *_args, **_kwargs: None,
        to_list=lambda: [],
    )
    observability_module.build_debug_response = lambda **_kwargs: {"debug": True}

    scoring_module = ModuleType("application.usecases.share_resolver.scoring")
    scoring_module.compute_collision_risk = lambda _title: {"collision_risky": False, "matched_words": []}

    stage_strategy_module = ModuleType("application.usecases.share_resolver.stage_strategy")
    stage_strategy_module.detect_bilingual_evidence = lambda **_kwargs: {"has_bilingual": False}

    live_hints_detection = ModuleType("application.usecases.share_resolver.hints.hints_detection")

    def _detect_multi_season_markers(texts):  # type: ignore[no-untyped-def]
        seen.append(("multi", list(texts)))
        return {"is_multi_season": True, "seasons": [2, 4], "recommended_season": 2}

    def _detect_mixed_content(texts):  # type: ignore[no-untyped-def]
        seen.append(("mixed", list(texts)))
        return {"is_mixed": True, "has_movie_markers": True, "has_tv_markers": False}

    def _detect_part_markers(texts):  # type: ignore[no-untyped-def]
        seen.append(("part", list(texts)))
        return {"has_part_marker": True, "part_numbers": [3]}

    live_hints_detection._detect_multi_season_markers = _detect_multi_season_markers
    live_hints_detection._detect_mixed_content = _detect_mixed_content
    live_hints_detection._detect_part_markers = _detect_part_markers

    integration_support_module = ModuleType("application.usecases.share_resolver.integration_support")
    integration_support_module.__file__ = str(INTEGRATION_SUPPORT_PATH)
    integration_support_module.__package__ = "application.usecases.share_resolver"

    module = ModuleType("application.usecases.share_resolver.integration")
    module.__file__ = str(ROOT / "application/usecases/share_resolver/integration.py")
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.autopick": autopick_module,
        "application.usecases.share_resolver.evidence_level": evidence_level_module,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.observability": observability_module,
        "application.usecases.share_resolver.scoring": scoring_module,
        "application.usecases.share_resolver.stage_strategy": stage_strategy_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_detection": live_hints_detection,
        "application.usecases.share_resolver.integration_support": integration_support_module,
        "application.usecases.share_resolver.integration": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(
        compile(INTEGRATION_SUPPORT_PATH.read_text(encoding="utf-8"), str(INTEGRATION_SUPPORT_PATH), "exec"),
        integration_support_module.__dict__,
    )
    return integration_support_module, seen


def test_integration_support_detection_helpers_use_live_hints_detection(monkeypatch) -> None:
    module, seen = _load_integration_support_with_live_hints_detection(monkeypatch)

    multi = module.detect_multi_season_markers(
        share_title="Share Title",
        filename="file.mkv",
        video_samples=["sample-1", "sample-2"],
    )
    mixed = module.detect_mixed_content(
        share_title="Share Title",
        filename="file.mkv",
        video_samples=["sample-1", "sample-2"],
    )
    part = module.detect_part_markers("Share Title", "file.mkv")

    assert multi == {"is_multi_season": True, "seasons": [2, 4], "preferred_season": 2}
    assert mixed == {"is_mixed": True, "has_movie_markers": True, "has_tv_markers": False}
    assert part == {"is_part_movie": True, "part_number": 3}
    assert seen == [
        ("multi", ["Share Title", "file.mkv", "sample-1", "sample-2"]),
        ("mixed", ["Share Title", "file.mkv", "sample-1", "sample-2"]),
        ("part", ["Share Title", "file.mkv"]),
    ]


def test_integration_support_source_uses_direct_hints_detection_import() -> None:
    source = INTEGRATION_SUPPORT_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.hints.hints_detection")' in source
    assert "import re" not in source
