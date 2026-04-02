from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "application/usecases/share_resolver/usecase.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _async_raiser(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"stale alias should not be used: {name}")

    return _async_raiser


def _load_usecase_with_stale_snapshot(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda *_args, **_kwargs: SimpleNamespace()
    core_logging.get_biz_logger_adapter = lambda *_args, **_kwargs: SimpleNamespace()
    core_logging.get_trace_id = lambda: "trace-287"

    cache_module = ModuleType("application.usecases.share_resolver.cache")
    cache_module.resolve_from_caches_initial = lambda *_args, **_kwargs: None
    cache_module.resolve_from_caches_with_sig = lambda *_args, **_kwargs: None

    decision_rules_module = ModuleType("application.usecases.share_resolver.decision_rules")
    decision_rules_module.decide_best_candidate = _raise_stale("decision_rules.decide_best_candidate")

    flow_candidate_helpers_module = ModuleType("application.usecases.share_resolver.flow_candidate_helpers")

    async def _resolve_candidate_flow(_command, _state, **kwargs):  # type: ignore[no-untyped-def]
        evidence = await kwargs["fetch_share_evidence_func"](
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="",
        )
        return {"evidence": evidence}

    flow_candidate_helpers_module.resolve_candidate_flow = _resolve_candidate_flow

    flow_explicit_module = ModuleType("application.usecases.share_resolver.flow_explicit")
    flow_explicit_module.resolve_explicit_flow = _raise_stale("flow_explicit.resolve_explicit_flow")

    flow_finalize_module = ModuleType("application.usecases.share_resolver.flow_finalize")

    async def _finalize_share_resolution(*_args, branch_result, **_kwargs):  # type: ignore[no-untyped-def]
        return branch_result

    flow_finalize_module.finalize_share_resolution = _finalize_share_resolution

    flow_prepare_module = ModuleType("application.usecases.share_resolver.flow_prepare")

    async def _prepare_share_resolution(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    flow_prepare_module.prepare_share_resolution = _prepare_share_resolution

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")

    class ResolveShareCommand:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class ResolveShareState:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    flow_types_module.ResolveShareCommand = ResolveShareCommand
    flow_types_module.ResolveShareState = ResolveShareState

    gateways_module = ModuleType("application.usecases.share_resolver.gateways")
    gateways_module.tmdb_detail_safe = lambda *_args, **_kwargs: None

    hints_core_module = ModuleType("application.usecases.share_resolver.hints.hints_core")
    hints_core_module.build_hint_pack = lambda **_kwargs: {"from": "live-hints-core"}

    persist_module = ModuleType("application.usecases.share_resolver.persist")
    persist_module.finalize = lambda *_args, **_kwargs: None

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.share115 = lambda: "live-share115"
    ports_access_module.tmdb = lambda: "live-usecase-tmdb"

    pre_resolve_module = ModuleType("application.usecases.share_resolver.pre_resolve")

    async def _pre_resolve_from_names_and_caches(**_kwargs):  # type: ignore[no-untyped-def]
        return {"from": "live-pre-resolve"}

    pre_resolve_module.pre_resolve_from_names_and_caches = _pre_resolve_from_names_and_caches

    repo_module = ModuleType("application.usecases.share_resolver.repo")
    repo_module.cleanup_pending = lambda *_args, **_kwargs: None
    repo_module.get_mapping = lambda *_args, **_kwargs: None
    repo_module.init_db = lambda: None
    repo_module.upsert_mapping = lambda *_args, **_kwargs: None

    stale_snapshot_module = ModuleType("application.usecases.share_resolver.snapshot")
    stale_snapshot_module.fetch_share_evidence = _raise_stale("snapshot.fetch_share_evidence")

    live_snapshot_scan_flow_module = ModuleType("application.usecases.share_resolver.snapshot_scan_flow")

    async def _fetch_share_evidence(**_kwargs):  # type: ignore[no-untyped-def]
        return {"from": "live-snapshot-scan-flow"}

    live_snapshot_scan_flow_module.fetch_share_evidence = _fetch_share_evidence

    tmdb_candidate_flow_module = ModuleType("application.usecases.share_resolver.tmdb_candidate_flow")
    tmdb_candidate_flow_module.build_candidate_sets = lambda *_args, **_kwargs: {}

    module = ModuleType("application.usecases.share_resolver.usecase")
    module.__file__ = str(USECASE_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.cache": cache_module,
        "application.usecases.share_resolver.decision_rules": decision_rules_module,
        "application.usecases.share_resolver.flow_candidate_helpers": flow_candidate_helpers_module,
        "application.usecases.share_resolver.flow_explicit": flow_explicit_module,
        "application.usecases.share_resolver.flow_finalize": flow_finalize_module,
        "application.usecases.share_resolver.flow_prepare": flow_prepare_module,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.gateways": gateways_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_core": hints_core_module,
        "application.usecases.share_resolver.persist": persist_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.pre_resolve": pre_resolve_module,
        "application.usecases.share_resolver.repo": repo_module,
        "application.usecases.share_resolver.snapshot": stale_snapshot_module,
        "application.usecases.share_resolver.snapshot_scan_flow": live_snapshot_scan_flow_module,
        "application.usecases.share_resolver.tmdb_candidate_flow": tmdb_candidate_flow_module,
        "application.usecases.share_resolver.usecase": module,
        "core.logging": core_logging,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.hints = hints_pkg

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), module.__dict__)
    return module


def test_usecase_uses_live_snapshot_scan_flow_instead_of_snapshot_facade(monkeypatch) -> None:
    module = _load_usecase_with_stale_snapshot(monkeypatch)

    result = asyncio.run(
        module._resolve_tmdb_for_share(
            chat_id=1,
            user_id=2,
            share_url="https://115.com/s/demo",
        )
    )

    assert result == {"evidence": {"from": "live-snapshot-scan-flow"}}


def test_usecase_source_uses_direct_snapshot_scan_flow_import() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from .snapshot import fetch_share_evidence" not in source
    assert "from .snapshot_scan_flow import fetch_share_evidence" in source
