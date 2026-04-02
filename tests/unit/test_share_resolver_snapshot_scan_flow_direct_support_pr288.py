from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_SCAN_FLOW_PATH = ROOT / "application/usecases/share_resolver/snapshot_scan_flow.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale snapshot facade::{name}")

    return _boom


async def _raise_stale_async(name: str):
    raise AssertionError(f"不应命中 stale snapshot facade::{name}")


def _load_snapshot_scan_flow_with_stale_snapshot(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.ShareEvidenceState = dict
    flow_types_module.build_share_evidence_result_payload = lambda **kwargs: dict(kwargs)
    flow_types_module.share_evidence_state_from_payload = lambda payload: dict(payload)

    snapshot_support_module = ModuleType("application.usecases.share_resolver.snapshot_support")

    async def _get_lock(_share_code: str) -> asyncio.Lock:
        return asyncio.Lock()

    async def _run_parallel_scan(**_kwargs):  # type: ignore[no-untyped-def]
        return {"ok": True, "best_file": "demo.mkv"}, "live-support-scan"

    snapshot_support_module._cache_hit_result = lambda cached, **_kwargs: dict(cached)
    snapshot_support_module._elapsed_ms = lambda _t0: 0
    snapshot_support_module._failure_result = lambda **_kwargs: {"ok": False, "from": "live-support-failure"}
    snapshot_support_module._get_cache = lambda *_args, **_kwargs: None
    snapshot_support_module._get_lock = _get_lock
    snapshot_support_module._looks_temp_unavailable = lambda _reason: False
    snapshot_support_module._run_parallel_scan = _run_parallel_scan
    snapshot_support_module._scan_settings = lambda: {"fast_timeout": 1.0}
    snapshot_support_module._set_cache = lambda *_args, **_kwargs: None
    snapshot_support_module._settings_float = lambda _name, default, **_kwargs: float(default)
    snapshot_support_module._success_result = lambda _best, *, scan_strategy, **_kwargs: {
        "ok": True,
        "from": "live-snapshot-support",
        "scan_strategy": scan_strategy,
    }
    snapshot_support_module.logger = SimpleNamespace(fail=lambda *_args, **_kwargs: None)

    stale_snapshot_module = ModuleType("application.usecases.share_resolver.snapshot")
    stale_snapshot_module._cache_hit_result = _raise_stale("_cache_hit_result")
    stale_snapshot_module._elapsed_ms = _raise_stale("_elapsed_ms")
    stale_snapshot_module._failure_result = _raise_stale("_failure_result")
    stale_snapshot_module._get_cache = _raise_stale("_get_cache")
    stale_snapshot_module._get_lock = _raise_stale_async
    stale_snapshot_module._looks_temp_unavailable = _raise_stale("_looks_temp_unavailable")
    stale_snapshot_module._run_parallel_scan = _raise_stale_async
    stale_snapshot_module._scan_settings = _raise_stale("_scan_settings")
    stale_snapshot_module._set_cache = _raise_stale("_set_cache")
    stale_snapshot_module._settings_float = _raise_stale("_settings_float")
    stale_snapshot_module._success_result = _raise_stale("_success_result")
    stale_snapshot_module.logger = SimpleNamespace(fail=_raise_stale("logger.fail"))

    module = ModuleType("application.usecases.share_resolver.snapshot_scan_flow")
    module.__file__ = str(SNAPSHOT_SCAN_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.snapshot": stale_snapshot_module,
        "application.usecases.share_resolver.snapshot_support": snapshot_support_module,
        "application.usecases.share_resolver.snapshot_scan_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(SNAPSHOT_SCAN_FLOW_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_SCAN_FLOW_PATH), "exec"), module.__dict__)
    return module


def test_snapshot_scan_flow_uses_live_snapshot_support_instead_of_snapshot_facade(monkeypatch) -> None:
    module = _load_snapshot_scan_flow_with_stale_snapshot(monkeypatch)

    result = asyncio.run(
        module.fetch_share_evidence(
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            decision_trace=["start"],
        )
    )

    assert result == {
        "ok": True,
        "from": "live-snapshot-support",
        "scan_strategy": "live-support-scan",
    }


def test_snapshot_scan_flow_source_uses_direct_snapshot_support_import() -> None:
    source = SNAPSHOT_SCAN_FLOW_PATH.read_text(encoding="utf-8")

    assert "from .snapshot import (" not in source
    assert "from .snapshot_support import (" in source
