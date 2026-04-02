from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PATH = ROOT / "application/usecases/share_resolver/snapshot.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale snapshot support::{name}")

    return _boom


async def _raise_stale_async(*_args, **_kwargs):  # type: ignore[no-untyped-def]
    raise AssertionError("不应命中 stale snapshot support::async")


def _load_snapshot_with_stale_scan_support(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")

    snapshot_support_module = ModuleType("application.usecases.share_resolver.snapshot_support")
    snapshot_support_module._cache_hit_result = _raise_stale("_cache_hit_result")
    snapshot_support_module._elapsed_ms = _raise_stale("_elapsed_ms")
    snapshot_support_module._failure_result = _raise_stale("_failure_result")
    snapshot_support_module._get_cache = _raise_stale("_get_cache")
    snapshot_support_module._get_lock = _raise_stale_async
    snapshot_support_module._is_evidence_weak = lambda *_args, **_kwargs: False
    snapshot_support_module._is_strong_evidence = lambda *_args, **_kwargs: False
    snapshot_support_module._looks_temp_unavailable = _raise_stale("_looks_temp_unavailable")
    snapshot_support_module._run_parallel_scan = _raise_stale_async
    snapshot_support_module._scan_settings = _raise_stale("_scan_settings")
    snapshot_support_module._set_cache = _raise_stale("_set_cache")
    snapshot_support_module._settings_float = _raise_stale("_settings_float")
    snapshot_support_module._settings_int = _raise_stale("_settings_int")
    snapshot_support_module._success_result = _raise_stale("_success_result")
    snapshot_support_module.logger = SimpleNamespace(fail=_raise_stale("logger.fail"))

    live_snapshot_scan_flow = ModuleType("application.usecases.share_resolver.snapshot_scan_flow")

    async def _fetch_share_evidence_payload(**kwargs):  # type: ignore[no-untyped-def]
        return {
            "ok": True,
            "from": "live-scan-payload",
            "share_code": kwargs["share_code"],
            "receive_code": kwargs["receive_code"],
        }

    live_snapshot_scan_flow._fetch_share_evidence_payload = _fetch_share_evidence_payload

    stale_snapshot_scan_flow = ModuleType("stale_snapshot_scan_flow")
    stale_snapshot_scan_flow._fetch_share_evidence_payload = _raise_stale_async

    module = ModuleType("application.usecases.share_resolver.snapshot")
    module.__file__ = str(SNAPSHOT_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.snapshot_support": snapshot_support_module,
        "application.usecases.share_resolver.snapshot_scan_flow": live_snapshot_scan_flow,
        "application.usecases.share_resolver.snapshot": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    resolver_pkg.snapshot_scan_flow = stale_snapshot_scan_flow

    exec(compile(SNAPSHOT_PATH.read_text(encoding="utf-8"), str(SNAPSHOT_PATH), "exec"), module.__dict__)
    return module


def test_snapshot_impl_uses_live_scan_flow_payload_helper(monkeypatch) -> None:
    module = _load_snapshot_with_stale_scan_support(monkeypatch)

    result = asyncio.run(
        module._fetch_share_evidence_impl(
            share_url="https://115.com/s/demo",
            share_code="demo",
            receive_code="pw",
            decision_trace=["start"],
        )
    )

    assert result == {
        "ok": True,
        "from": "live-scan-payload",
        "share_code": "demo",
        "receive_code": "pw",
    }


def test_snapshot_source_routes_impl_to_snapshot_scan_flow_payload_helper() -> None:
    source = SNAPSHOT_PATH.read_text(encoding="utf-8")

    assert "async def _fetch_share_evidence_impl(" in source
    assert "return await _snapshot_scan_flow_module()._fetch_share_evidence_payload(" in source
