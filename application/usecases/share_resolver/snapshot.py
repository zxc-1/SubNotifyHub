from __future__ import annotations

from importlib import import_module
from typing import Any, Optional

from .snapshot_support import (
    _cache_hit_result,
    _elapsed_ms,
    _failure_result,
    _get_cache,
    _get_lock,
    _is_evidence_weak,
    _is_strong_evidence,
    _looks_temp_unavailable,
    _run_parallel_scan,
    _scan_settings,
    _set_cache,
    _settings_float,
    _settings_int,
    _success_result,
    logger,
)

"""Share evidence snapshot facade for TMDB resolver."""


_PATCHABLE_EXPORTS = (
    "_do_fast_scan",
    "_do_deep1_scan",
    "_do_deep2_scan",
    "_get_cache",
    "_get_lock",
    "_set_cache",
)


def _snapshot_support_module():
    return import_module("application.usecases.share_resolver.snapshot_support")


def _optional_support_export(name: str):
    return getattr(_snapshot_support_module(), name, None)


async def _missing_snapshot_support_export(*_args, **_kwargs):
    raise AttributeError("snapshot_support export is unavailable")


_do_fast_scan = _optional_support_export("_do_fast_scan") or _missing_snapshot_support_export
_do_deep1_scan = _optional_support_export("_do_deep1_scan") or _missing_snapshot_support_export
_do_deep2_scan = _optional_support_export("_do_deep2_scan") or _missing_snapshot_support_export


def _sync_patch_exports() -> None:
    support_mod = _snapshot_support_module()
    flow_mod = import_module("application.usecases.share_resolver.snapshot_scan_flow")
    for name in _PATCHABLE_EXPORTS:
        value = globals()[name]
        setattr(support_mod, name, value)
        setattr(flow_mod, name, value)


def _snapshot_scan_flow_module():
    _sync_patch_exports()
    return import_module("application.usecases.share_resolver.snapshot_scan_flow")


async def _fetch_share_evidence_impl(
    *,
    share_url: str,
    share_code: str,
    receive_code: str,
    decision_trace: Optional[list[str]] = None,
) -> dict[str, Any]:
    """兼容旧入口：保留原始 payload 实现给历史补丁点使用。"""
    return await _snapshot_scan_flow_module()._fetch_share_evidence_payload(
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        decision_trace=decision_trace,
    )


async def fetch_share_evidence(
    *,
    share_url: str,
    share_code: str,
    receive_code: str,
    decision_trace: Optional[list[str]] = None,
) -> dict[str, Any]:
    return await _snapshot_scan_flow_module().fetch_share_evidence(
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        decision_trace=decision_trace,
    )


__all__ = [
    "_cache_hit_result",
    "_do_deep1_scan",
    "_do_deep2_scan",
    "_do_fast_scan",
    "_elapsed_ms",
    "_failure_result",
    "_fetch_share_evidence_impl",
    "_get_cache",
    "_get_lock",
    "_is_evidence_weak",
    "_is_strong_evidence",
    "_looks_temp_unavailable",
    "_run_parallel_scan",
    "_scan_settings",
    "_set_cache",
    "_settings_float",
    "_settings_int",
    "_success_result",
    "fetch_share_evidence",
    "logger",
]
