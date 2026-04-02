from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PATH = ROOT / "application/usecases/share_resolver/snapshot.py"
SNAPSHOT_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/snapshot_support.py"
PERSIST_PATH = ROOT / "application/usecases/share_resolver/persist.py"
PERSIST_FINALIZE_FLOW_PATH = ROOT / "application/usecases/share_resolver/persist_finalize_flow.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale snapshot/persist helper::{name}")

    return _boom


def _load_snapshot_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")
    hints_validation_module = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation_module._fast_hint_strong = lambda *_args, **_kwargs: False
    hints_validation_module._is_garbage_hint = lambda *_args, **_kwargs: False
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger_adapter = lambda *_args, **_kwargs: SimpleNamespace(
        warn_once=lambda *_a, **_k: None,
        detail=lambda *_a, **_k: None,
        fail=lambda *_a, **_k: None,
    )
    task_registry_module = ModuleType("core.task_registry")
    task_registry_module.create_task_logged = lambda coro, *_args, **_kwargs: coro
    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace()
    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.share115 = lambda: SimpleNamespace(resolve_best_video_for_share=lambda **_kwargs: {})
    signatures_module = ModuleType("application.usecases.share_resolver.signatures")
    signatures_module.compute_share_file_sig = lambda **_kwargs: "sig"

    live_snapshot_scan_flow = ModuleType("application.usecases.share_resolver.snapshot_scan_flow")

    async def _fetch_share_evidence(**kwargs):  # type: ignore[no-untyped-def]
        return {"ok": True, "from": "live-scan", "share_code": kwargs["share_code"]}

    live_snapshot_scan_flow.fetch_share_evidence = _fetch_share_evidence

    stale_snapshot_scan_flow = ModuleType("stale_snapshot_scan_flow")
    stale_snapshot_scan_flow.fetch_share_evidence = _raise_stale("snapshot_scan_flow.fetch_share_evidence")

    snapshot_support_module = ModuleType("application.usecases.share_resolver.snapshot_support")
    snapshot_support_module.__file__ = str(SNAPSHOT_SUPPORT_PATH)
    snapshot_support_module.__package__ = "application.usecases.share_resolver"

    module = ModuleType("application.usecases.share_resolver.snapshot")
    module.__file__ = str(SNAPSHOT_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.signatures": signatures_module,
        "application.usecases.share_resolver.snapshot_support": snapshot_support_module,
        "application.usecases.share_resolver.snapshot_scan_flow": live_snapshot_scan_flow,
        "application.usecases.share_resolver.snapshot": module,
        "core.logging": core_logging,
        "core.task_registry": task_registry_module,
        "ports.settings_provider": settings_provider_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.snapshot_scan_flow = stale_snapshot_scan_flow

    exec(
        compile(SNAPSHOT_SUPPORT_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_SUPPORT_PATH), "exec"),
        snapshot_support_module.__dict__,
    )
    exec(compile(SNAPSHOT_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_PATH), "exec"), module.__dict__)
    return module


def _load_persist_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: SimpleNamespace()
    repo_module = ModuleType("application.usecases.share_resolver.repo")
    repo_module.create_pending_choice = lambda **_kwargs: "choice-token"
    repo_module.upsert_mapping = lambda **_kwargs: None
    repo_module.upsert_series_mapping = lambda **_kwargs: None
    repo_module.upsert_title_mapping = lambda **_kwargs: None

    stale_persist_finalize_flow = ModuleType("stale_persist_finalize_flow")
    stale_persist_finalize_flow.finalize = _raise_stale("persist_finalize_flow.finalize")

    module = ModuleType("application.usecases.share_resolver.persist")
    module.__file__ = str(PERSIST_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.repo": repo_module,
        "application.usecases.share_resolver.persist": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.persist_finalize_flow = stale_persist_finalize_flow

    exec(compile(PERSIST_PATH.read_text(encoding="utf-8"), str(PERSIST_PATH), "exec"), module.__dict__)

    async def _finalize(**kwargs):  # type: ignore[no-untyped-def]
        return {"ok": True, "from": "live-shared-finalize", "share_code": kwargs["share_code"]}

    module._finalize_impl = _finalize
    return module


def _load_persist_finalize_flow_with_stale_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    live_persist = ModuleType("application.usecases.share_resolver.persist")

    async def _finalize(**kwargs):  # type: ignore[no-untyped-def]
        return {"ok": True, "from": "live-shared-finalize", "decision": kwargs["decision"]}

    live_persist.__dict__["finalize"] = _finalize

    stale_persist = ModuleType("stale_persist")
    stale_persist.__dict__["finalize"] = _raise_stale("persist.finalize")

    module = ModuleType("application.usecases.share_resolver.persist_finalize_flow")
    module.__file__ = str(PERSIST_FINALIZE_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.persist": live_persist,
        "application.usecases.share_resolver.persist_finalize_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.persist = stale_persist

    exec(
        compile(PERSIST_FINALIZE_FLOW_PATH.read_text(encoding="utf-8"), str(PERSIST_FINALIZE_FLOW_PATH), "exec"),
        module.__dict__,
    )
    return module


def test_snapshot_wrapper_uses_direct_live_scan_submodule(monkeypatch) -> None:
    module = _load_snapshot_with_stale_alias(monkeypatch)

    result = asyncio.run(
        module.fetch_share_evidence(
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            decision_trace=["start"],
        )
    )

    assert result == {"ok": True, "from": "live-scan", "share_code": "demo"}


def test_persist_finalize_uses_local_finalize_impl(monkeypatch) -> None:
    module = _load_persist_with_stale_alias(monkeypatch)

    result = asyncio.run(
        module.finalize(
            chat_id=1,
            user_id=2,
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            file_sig="sig",
            share_title="Dune",
            filename="Dune.mkv",
            hint_name="Dune",
            q_title="Dune",
            q_year=2024,
            used_title="Dune",
            used_year=2024,
            used_mt="movie",
            used_season=None,
            force_mt="movie",
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )
    )

    assert result == {"ok": True, "from": "live-shared-finalize", "share_code": "demo"}


def test_persist_finalize_flow_uses_direct_live_persist_submodule(monkeypatch) -> None:
    module = _load_persist_finalize_flow_with_stale_alias(monkeypatch)

    result = asyncio.run(
        module.finalize(
            from_source="auto",
            chat_id=1,
            user_id=2,
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            file_sig="sig",
            share_title="Dune",
            filename="Dune.mkv",
            hint_name="Dune",
            q_title="Dune",
            q_year=2024,
            used_title="Dune",
            used_year=2024,
            used_mt="movie",
            used_season=None,
            force_mt="movie",
            evidence_temp_unavailable=False,
            evidence_weak=False,
            decision="auto_bind",
        )
    )

    assert result == {"ok": True, "from": "live-shared-finalize", "decision": "auto_bind"}


def test_persist_finalize_flow_keeps_shared_finalize_monkeypatch_entry(monkeypatch) -> None:
    module = _load_persist_finalize_flow_with_stale_alias(monkeypatch)

    async def _fake_shared_finalize(**kwargs):  # type: ignore[no-untyped-def]
        return {"ok": True, "from": "patched", "decision": kwargs["decision"]}

    monkeypatch.setattr(module, "_SHARED_FINALIZE", _fake_shared_finalize, raising=False)

    result = asyncio.run(
        module.finalize(
            from_source="auto",
            chat_id=1,
            user_id=2,
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            file_sig="sig",
            share_title="Dune",
            filename="Dune.mkv",
            hint_name="Dune",
            q_title="Dune",
            q_year=2024,
            used_title="Dune",
            used_year=2024,
            used_mt="movie",
            used_season=None,
            force_mt="movie",
            evidence_temp_unavailable=False,
            evidence_weak=False,
            decision="patched",
        )
    )

    assert result == {"ok": True, "from": "patched", "decision": "patched"}


def test_snapshot_and_persist_sources_use_direct_submodule_imports() -> None:
    snapshot_source = SNAPSHOT_PATH.read_text(encoding="utf-8")
    persist_source = PERSIST_PATH.read_text(encoding="utf-8")
    persist_finalize_flow_source = PERSIST_FINALIZE_FLOW_PATH.read_text(encoding="utf-8")

    assert "from . import snapshot_scan_flow" not in snapshot_source
    assert 'import_module("application.usecases.share_resolver.snapshot_scan_flow")' in snapshot_source

    assert 'import_module("application.usecases.share_resolver.persist_finalize_flow")' not in persist_source
    assert "return await _finalize_impl(" in persist_source

    assert "from . import persist as _persist_module" not in persist_finalize_flow_source
    assert 'import_module("application.usecases.share_resolver.persist")' in persist_finalize_flow_source
