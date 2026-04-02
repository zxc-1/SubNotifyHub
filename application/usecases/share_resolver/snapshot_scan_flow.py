from __future__ import annotations

import time
from typing import Any

from .flow_types import (
    ShareEvidenceState,
    build_share_evidence_result_payload,
    share_evidence_state_from_payload,
)
from .snapshot_support import (
    _cache_hit_result,
    _elapsed_ms,
    _failure_result,
    _get_cache,
    _get_lock,
    _looks_temp_unavailable,
    _run_parallel_scan,
    _scan_settings,
    _set_cache,
    _settings_float,
    _success_result,
    logger,
)


def _state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
    return share_evidence_state_from_payload(payload)


async def _fetch_share_evidence_payload(
    *,
    share_url: str,
    share_code: str,
    receive_code: str,
    decision_trace: list[str] | None = None,
) -> dict[str, Any]:
    del share_url
    t0 = time.perf_counter()
    trace = decision_trace if isinstance(decision_trace, list) else None
    share_code_value = str(share_code or "").strip()
    receive_code_value = str(receive_code or "").strip()
    if not share_code_value:
        return {
            "ok": False,
            "reason": "share_code_missing",
            "temp_unavailable": False,
            "elapsed_ms": _elapsed_ms(t0),
        }

    key = (share_code_value, receive_code_value or "")
    ttl_ok = _settings_float("SHARE115_EVIDENCE_CACHE_TTL_SEC", 120.0, lo=15.0, hi=3600.0)
    cached = _get_cache(key, ttl_ok)
    if cached and cached.get("ok"):
        return _cache_hit_result(cached, trace=trace, trace_tag="evidence:cache_hit", t0=t0)

    lock = await _get_lock(share_code_value)
    async with lock:
        cached2 = _get_cache(key, ttl_ok)
        if cached2 and cached2.get("ok"):
            return _cache_hit_result(cached2, trace=trace, trace_tag="evidence:cache_hit_locked", t0=t0)
        try:
            best, scan_strategy = await _run_parallel_scan(
                sc=share_code_value,
                rc=receive_code_value,
                settings=_scan_settings(),
                trace=trace,
            )
        except Exception as exc:
            reason = str(exc).strip() or type(exc).__name__
            if trace is not None:
                trace.append(f"evidence:exception:{type(exc).__name__}")
            logger.fail(
                "证据快照生成失败：无法从分享中提取足够证据。建议：请检查分享链接是否可访问、115/网络是否正常，以及日志中的 site/traceback 定位具体失败点。",
                exc=exc,
                share_code=str(share_code_value or ""),
                reason=str(reason)[:120],
            )
            return {
                "ok": False,
                "reason": reason,
                "temp_unavailable": _looks_temp_unavailable(reason),
                "elapsed_ms": _elapsed_ms(t0),
                "scan_strategy": "unknown",
            }

        if not isinstance(best, dict) or not best.get("ok"):
            return _failure_result(best=best, scan_strategy=scan_strategy, trace=trace, t0=t0)

        out = _success_result(best, sc=share_code_value, rc=receive_code_value, scan_strategy=scan_strategy, t0=t0)
        _set_cache(key, out)
        return out


async def fetch_share_evidence(**kwargs):
    payload = await _fetch_share_evidence_payload(**kwargs)
    return build_share_evidence_result_payload(**(payload if isinstance(payload, dict) else {}))


__all__ = ["fetch_share_evidence"]
