from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_PATH = ROOT / "application/usecases/share_resolver/integration.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 integration.py 旧主函数依赖::{name}")

    return _boom


def _load_integration_with_live_support(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    sys_modules = __import__("sys").modules
    seen: dict[str, object] = {}

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    integration_support_module = ModuleType("application.usecases.share_resolver.integration_support")

    async def _resolve_share_to_tmdb_optimized(**kwargs):  # type: ignore[no-untyped-def]
        seen["kwargs"] = dict(kwargs)
        return {
            "ok": True,
            "from": "live-integration-support",
            "share_code": kwargs["share_code"],
        }

    integration_support_module.resolve_share_to_tmdb_optimized = _resolve_share_to_tmdb_optimized

    autopick_module = ModuleType("application.usecases.share_resolver.autopick")
    autopick_module.build_autopick_context_from_dict = _raise_stale("build_autopick_context_from_dict")

    evidence_level_module = ModuleType("application.usecases.share_resolver.evidence_level")
    evidence_level_module.compute_evidence_level = _raise_stale("compute_evidence_level")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.hint_pack_state_from_payload = _raise_stale("hint_pack_state_from_payload")

    observability_module = ModuleType("application.usecases.share_resolver.observability")
    observability_module.DecisionTrace = _raise_stale("DecisionTrace")
    observability_module.build_debug_response = _raise_stale("build_debug_response")

    scoring_module = ModuleType("application.usecases.share_resolver.scoring")
    scoring_module.compute_collision_risk = _raise_stale("compute_collision_risk")

    stage_strategy_module = ModuleType("application.usecases.share_resolver.stage_strategy")
    stage_strategy_module.detect_bilingual_evidence = _raise_stale("detect_bilingual_evidence")

    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_detection_module = ModuleType("application.usecases.share_resolver.hints.hints_detection")
    hints_detection_module._detect_multi_season_markers = _raise_stale("_detect_multi_season_markers")
    hints_detection_module._detect_mixed_content = _raise_stale("_detect_mixed_content")
    hints_detection_module._detect_part_markers = _raise_stale("_detect_part_markers")

    core_pkg = _make_package("core")
    core_logging_module = ModuleType("core.logging")
    core_logging_module.get_biz_logger_adapter = lambda _name: SimpleNamespace()

    module = ModuleType("application.usecases.share_resolver.integration")
    module.__file__ = str(INTEGRATION_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.integration_support": integration_support_module,
        "application.usecases.share_resolver.autopick": autopick_module,
        "application.usecases.share_resolver.evidence_level": evidence_level_module,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.observability": observability_module,
        "application.usecases.share_resolver.scoring": scoring_module,
        "application.usecases.share_resolver.stage_strategy": stage_strategy_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_detection": hints_detection_module,
        "application.usecases.share_resolver.integration": module,
        "core": core_pkg,
        "core.logging": core_logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    with pytest.warns(DeprecationWarning, match=r"integration\.py is deprecated\. Use tmdb_lookup\.py directly instead"):
        exec(compile(INTEGRATION_PATH.read_text(encoding="utf-8"), str(INTEGRATION_PATH), "exec"), module.__dict__)
    return module, seen


def test_integration_main_wrapper_uses_live_integration_support(monkeypatch) -> None:
    module, seen = _load_integration_with_live_support(monkeypatch)

    result = asyncio.run(
        module.resolve_share_to_tmdb_optimized(
            share_code="demo-share",
            receive_code="pw",
            hint_pack={"q_title": "Dune"},
            cached_strong={"tmdb_id": 1},
            cached_weak={"tmdb_id": 2},
            file_sig="sig-1",
            debug_mode=True,
        )
    )

    assert result == {
        "ok": True,
        "from": "live-integration-support",
        "share_code": "demo-share",
    }
    assert seen["kwargs"] == {
        "share_code": "demo-share",
        "receive_code": "pw",
        "hint_pack": {"q_title": "Dune"},
        "cached_strong": {"tmdb_id": 1},
        "cached_weak": {"tmdb_id": 2},
        "file_sig": "sig-1",
        "debug_mode": True,
    }


def test_integration_source_uses_runtime_support_delegate() -> None:
    source = INTEGRATION_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.integration_support")' in source
    assert "return await _integration_support_module().resolve_share_to_tmdb_optimized(" in source
