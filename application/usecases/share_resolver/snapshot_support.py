from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Optional

from core.logging import get_biz_logger_adapter
from core.loop_local import loop_local
from core.task_registry import create_task_logged
from ports.settings_provider import get_settings

from .hints.hints_validation import _fast_hint_strong, _is_garbage_hint
from .ports_access import share115
from .signatures import compute_share_file_sig

logger = get_biz_logger_adapter(__name__)


_EVIDENCE_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


@dataclass
class _EvidenceLockState:
    locks: dict[str, asyncio.Lock]
    lock_loops: dict[str, asyncio.AbstractEventLoop]
    last_used: dict[str, float]
    guard: asyncio.Lock


def _lock_state() -> _EvidenceLockState:
    return loop_local(
        "share_resolver:snapshot_support:evidence_locks",
        lambda: _EvidenceLockState(locks={}, lock_loops={}, last_used={}, guard=asyncio.Lock()),
    )


def _bound_to_other_loop(lock: asyncio.Lock, current_loop: asyncio.AbstractEventLoop) -> bool:
    bound_loop = getattr(lock, "_loop", None)
    return bound_loop is not None and bound_loop is not current_loop


def _looks_temp_unavailable(reason: str) -> bool:
    t = str(reason or "").lower()
    if not t:
        return False
    needles = [
        "429",
        "too many requests",
        "rate limit",
        "ratelimit",
        "too fast",
        "频繁",
        "过于频繁",
        "访问过快",
        "限制",
        "risk",
        "风控",
        "unauthorized",
        "cookie",
        "invalid",
        "need login",
        "login",
        "forbidden",
        "timeout",
        "timed out",
        "connect",
        "network",
        "remoteprotocol",
    ]
    return any(n in t for n in needles)


def _get_cache(key: tuple[str, str], ttl_sec: float) -> Optional[dict[str, Any]]:
    try:
        ts, val = _EVIDENCE_CACHE.get(key, (0.0, {}))
        if not isinstance(val, dict):
            return None
        age = time.monotonic() - float(ts)
        if age <= float(ttl_sec):
            return dict(val)
        _EVIDENCE_CACHE.pop(key, None)
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：分享证据缓存读取失败（已忽略） - key={key}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None
    return None


def _set_cache(key: tuple[str, str], val: dict[str, Any]) -> None:
    try:
        if len(_EVIDENCE_CACHE) > 2048:
            now = time.monotonic()
            stale_keys = [k for k, (ts, _v) in _EVIDENCE_CACHE.items() if (now - float(ts)) > 3600.0]
            for k in stale_keys[:512]:
                _EVIDENCE_CACHE.pop(k, None)
            if len(_EVIDENCE_CACHE) > 2048:
                for k, _ in sorted(_EVIDENCE_CACHE.items(), key=lambda kv: float(kv[1][0]))[:512]:
                    _EVIDENCE_CACHE.pop(k, None)
        _EVIDENCE_CACHE[key] = (float(time.monotonic()), dict(val))
    except (TypeError, ValueError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：分享证据缓存写入失败（已忽略） - key={key}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


async def _get_lock(share_code: str) -> asyncio.Lock:
    sc = str(share_code or "").strip()
    if not sc:
        return asyncio.Lock()
    state = _lock_state()
    current_loop = asyncio.get_running_loop()
    if not hasattr(state, "lock_loops"):
        state.lock_loops = {}
    if _bound_to_other_loop(state.guard, current_loop):
        state.guard = asyncio.Lock()
    async with state.guard:
        if len(state.locks) > 2048:
            now = time.monotonic()
            stale_before = now - 1800.0
            stale_keys = [k for k, t in state.last_used.items() if t < stale_before]
            for k in stale_keys:
                state.locks.pop(k, None)
                state.lock_loops.pop(k, None)
                state.last_used.pop(k, None)

        lk = state.locks.get(sc)
        lock_loop = state.lock_loops.get(sc)
        if lk is None or (lock_loop is not None and lock_loop is not current_loop) or _bound_to_other_loop(lk, current_loop):
            lk = asyncio.Lock()
            state.locks[sc] = lk
            state.lock_loops[sc] = current_loop
        state.last_used[sc] = time.monotonic()
        return lk


def _settings_int(name: str, default: int, *, lo: int | None = None, hi: int | None = None) -> int:
    try:
        s = get_settings()
        v = int(getattr(s, name, default) or default)
    except (ValueError, TypeError, AttributeError) as e:
        logger.detail(f"配置项读取失败，使用默认值 - name={name}, default={default}, 原因={type(e).__name__}")
        v = int(default)
    if lo is not None:
        v = max(int(lo), int(v))
    if hi is not None:
        v = min(int(hi), int(v))
    return int(v)


def _settings_float(name: str, default: float, *, lo: float | None = None, hi: float | None = None) -> float:
    try:
        s = get_settings()
        v = float(getattr(s, name, default) or default)
    except (ValueError, TypeError, AttributeError) as e:
        logger.detail(f"配置项读取失败，使用默认值 - name={name}, default={default}, 原因={type(e).__name__}")
        v = float(default)
    if lo is not None:
        v = max(float(lo), float(v))
    if hi is not None:
        v = min(float(hi), float(v))
    return float(v)


def _pick_title_probe(result: dict[str, Any]) -> str:
    hint_name = str(result.get("hint_name") or "").strip()
    share_title = str(result.get("share_title") or "").strip()
    filename = str(result.get("filename") or "").strip()
    title_probe = hint_name or share_title
    if title_probe:
        return title_probe
    if filename and len(filename) >= 8:
        name_without_ext = filename.rsplit(".", 1)[0] if "." in filename else filename
        if len(name_without_ext) >= 6:
            return name_without_ext
    return ""


def _is_meaningful_english_title(title_probe: str) -> bool:
    words = title_probe.split()
    if len(words) < 2 or len(title_probe) < 8:
        return False
    tech_terms = {"1080p", "2160p", "x264", "x265", "hevc", "avc", "bluray", "webrip", "hdr", "dv"}
    non_tech_words = [word for word in words if word.lower() not in tech_terms]
    return len(non_tech_words) >= 2


def _is_strong_evidence(result: dict[str, Any]) -> bool:
    if not isinstance(result, dict) or not result.get("ok"):
        return False
    if not result.get("best_file"):
        return False

    try:
        if _fast_hint_strong(result):
            return True
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：快速提示强度检查失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    title_probe = _pick_title_probe(result)
    if not title_probe or len(title_probe) <= 2:
        return False

    try:
        if _is_garbage_hint(title_probe):
            return False

        has_cjk = any("\u4e00" <= c <= "\u9fff" for c in title_probe)
        if has_cjk and len(title_probe) >= 4:
            return True

        if not has_cjk and _is_meaningful_english_title(title_probe):
            return True
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：强证据判断失败（已忽略） - title_probe={title_probe}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    return False


async def _do_fast_scan(
    sc: str,
    rc: str,
    timeout: float,
) -> dict[str, Any]:
    return await asyncio.wait_for(
        share115().resolve_best_video_for_share(
            share_code=sc,
            receive_code=rc or None,
            max_depth=0,
            max_dir_scans=0,
        ),
        timeout=timeout,
    )


async def _do_deep1_scan(
    sc: str,
    rc: str,
    timeout: float,
    max_depth: int,
    max_dir_scans: int,
) -> dict[str, Any]:
    return await asyncio.wait_for(
        share115().resolve_best_video_for_share(
            share_code=sc,
            receive_code=rc or None,
            max_depth=max_depth,
            max_dir_scans=max_dir_scans,
        ),
        timeout=timeout,
    )


async def _do_deep2_scan(
    sc: str,
    rc: str,
    timeout: float,
    max_depth: int,
    max_dir_scans: int,
) -> dict[str, Any]:
    return await asyncio.wait_for(
        share115().resolve_best_video_for_share(
            share_code=sc,
            receive_code=rc or None,
            max_depth=max_depth,
            max_dir_scans=max_dir_scans,
        ),
        timeout=timeout,
    )


def _elapsed_ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _cache_hit_result(cached: dict[str, Any], *, trace: Optional[list[str]], trace_tag: str, t0: float) -> dict[str, Any]:
    if trace is not None:
        trace.append(trace_tag)
    out = dict(cached)
    out["elapsed_ms"] = _elapsed_ms(t0)
    return out


def _scan_settings() -> dict[str, float | int]:
    return {
        "fast_timeout": _settings_float("SHARE115_SNAP_FAST_TIMEOUT_SEC", 3.5, lo=1.0, hi=30.0),
        "deep1_timeout": _settings_float("SHARE115_SNAP_DEEP1_TIMEOUT_SEC", 6.0, lo=1.0, hi=60.0),
        "deep2_timeout": _settings_float("SHARE115_SNAP_DEEP2_TIMEOUT_SEC", 10.0, lo=2.0, hi=90.0),
        "deep1_depth": _settings_int("SHARE115_SNAP_DEEP1_MAX_DEPTH", 10, lo=0, hi=50),
        "deep1_scans": _settings_int("SHARE115_SNAP_DEEP1_MAX_DIR_SCANS", 12, lo=0, hi=80),
        "deep2_depth": _settings_int("SHARE115_SNAP_DEEP2_MAX_DEPTH", 20, lo=0, hi=80),
        "deep2_scans": _settings_int("SHARE115_SNAP_DEEP2_MAX_DIR_SCANS", 25, lo=0, hi=150),
    }


async def _cleanup_task(task: Optional[asyncio.Task[dict[str, Any]]], name: str, trace: Optional[list[str]]) -> None:
    if task is None:
        return
    if task.done():
        try:
            task.result()
        except (asyncio.CancelledError, Exception):
            return
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass
    if trace is not None:
        trace.append(f"evidence:cleanup_{name}")


def _fast_scan_has_best_file(result: Optional[dict[str, Any]]) -> bool:
    return bool(isinstance(result, dict) and result.get("ok") and result.get("best_file"))


def _fast_scan_unknown_result(
    fast_ok: bool,
    fast_result: Optional[dict[str, Any]],
) -> tuple[dict[str, Any], str, bool, Optional[dict[str, Any]]]:
    return {}, "unknown", fast_ok, fast_result


async def _cancel_deep1_after_fast_strong(deep1_task: asyncio.Task[dict[str, Any]], trace: Optional[list[str]]) -> None:
    deep1_task.cancel()
    try:
        await deep1_task
    except asyncio.CancelledError:
        if trace is not None:
            trace.append("evidence:deep1_cancelled")


def _log_fast_scan_exception(sc: str, trace: Optional[list[str]]) -> None:
    if trace is not None:
        trace.append("evidence:fast_scan_error:Exception")
    logger.warn_once(
        "⚠️ 证据快照：fast_scan 执行异常：已降级继续（可能降低匹配准确性）。建议：请查看 traceback 并检查 share 访问/扫描逻辑与外部依赖状态。",
        key="suppressed:share_snapshot:fast_scan",
        share_code=str(sc or ""),
        exc_info=True,
    )


async def _await_fast_scan(
    *,
    sc: str,
    fast_task: asyncio.Task[dict[str, Any]],
    deep1_task: asyncio.Task[dict[str, Any]],
    trace: Optional[list[str]],
) -> tuple[dict[str, Any], str, bool, Optional[dict[str, Any]]]:
    fast_result: Optional[dict[str, Any]] = None
    fast_ok = False
    try:
        fast_result = await fast_task
        fast_ok = _fast_scan_has_best_file(fast_result)
        if not (fast_ok and _is_strong_evidence(fast_result)):
            return _fast_scan_unknown_result(fast_ok, fast_result)
        if trace is not None:
            trace.append("evidence:fast_scan_strong")
        await _cancel_deep1_after_fast_strong(deep1_task, trace)
        return fast_result, "fast_strong", fast_ok, fast_result
    except asyncio.TimeoutError:
        if trace is not None:
            trace.append("evidence:fast_scan_timeout")
    except asyncio.CancelledError:
        if trace is not None:
            trace.append("evidence:fast_scan_cancelled")
        raise
    except Exception:
        _log_fast_scan_exception(sc, trace)
    return _fast_scan_unknown_result(fast_ok, fast_result)


def _fallback_fast_weak(
    fast_ok: bool,
    fast_result: Optional[dict[str, Any]],
    trace: Optional[list[str]],
    trace_tag: Optional[str] = None,
) -> tuple[dict[str, Any], str]:
    if fast_ok and fast_result:
        if trace is not None and trace_tag:
            trace.append(trace_tag)
        return fast_result, "fast_weak"
    return {}, "unknown"


def _log_deep1_exception(sc: str, trace: Optional[list[str]]) -> None:
    if trace is not None:
        trace.append("evidence:deep1_error:Exception")
    logger.warn_once(
        "⚠️ 证据快照：deep1_scan 执行异常：已降级继续（可能降低匹配准确性）。建议：请查看 traceback 并检查 share 访问/扫描逻辑与外部依赖状态。",
        key="suppressed:share_snapshot:deep1_scan",
        share_code=str(sc or ""),
        exc_info=True,
    )


def _deep1_fallback(trace: Optional[list[str]], trace_tag: Optional[str], fast_ok: bool, fast_result: Optional[dict[str, Any]]) -> tuple[dict[str, Any], str]:
    best, strategy = _fallback_fast_weak(fast_ok, fast_result, trace, trace_tag)
    if best:
        return best, strategy
    return {}, "unknown"


async def _await_deep1_scan(
    *,
    sc: str,
    best: dict[str, Any],
    scan_strategy: str,
    deep1_task: asyncio.Task[dict[str, Any]],
    fast_ok: bool,
    fast_result: Optional[dict[str, Any]],
    trace: Optional[list[str]],
) -> tuple[dict[str, Any], str]:
    if best:
        return best, scan_strategy
    if trace is not None:
        trace.append("evidence:waiting_deep1")
    try:
        deep1_result = await deep1_task
        if isinstance(deep1_result, dict) and deep1_result.get("ok") and deep1_result.get("best_file"):
            if trace is not None:
                trace.append("evidence:deep1_success")
            return deep1_result, "deep1"
        return _deep1_fallback(trace, "evidence:fallback_to_fast_weak", fast_ok, fast_result)
    except asyncio.TimeoutError:
        return _deep1_fallback(trace, "evidence:deep1_timeout", fast_ok, fast_result)
    except asyncio.CancelledError:
        if trace is not None:
            trace.append("evidence:deep1_cancelled")
        raise
    except Exception:
        _log_deep1_exception(sc, trace)
        return _deep1_fallback(trace, None, fast_ok, fast_result)
    return {}, scan_strategy


async def _await_deep2_scan(
    *,
    sc: str,
    rc: str,
    best: dict[str, Any],
    scan_strategy: str,
    settings: dict[str, float | int],
    trace: Optional[list[str]],
) -> tuple[dict[str, Any], str]:
    if best:
        return best, scan_strategy
    if trace is not None:
        trace.append("evidence:deep_scan2")
    try:
        return (
            await _do_deep2_scan(
                sc,
                rc,
                float(settings["deep2_timeout"]),
                int(settings["deep2_depth"]),
                int(settings["deep2_scans"]),
            ),
            "deep2",
        )
    except asyncio.TimeoutError:
        if trace is not None:
            trace.append("evidence:deep2_timeout")
    except Exception:
        if trace is not None:
            trace.append("evidence:deep2_error:Exception")
        logger.warn_once(
            "⚠️ 证据快照：deep2_scan 执行异常：已降级继续（可能降低匹配准确性）。建议：请查看 traceback 并检查 share 访问/扫描逻辑与外部依赖状态。",
            key="suppressed:share_snapshot:deep2_scan",
            share_code=str(sc or ""),
            exc_info=True,
        )
    return {}, scan_strategy


async def _run_parallel_scan(
    *,
    sc: str,
    rc: str,
    settings: dict[str, float | int],
    trace: Optional[list[str]],
) -> tuple[dict[str, Any], str]:
    if trace is not None:
        trace.append("evidence:parallel_scan_start")

    fast_task = create_task_logged(
        _do_fast_scan(sc, rc, float(settings["fast_timeout"])),
        name=f"fast_scan_{sc}",
        log=logger,
    )
    deep1_task = create_task_logged(
        _do_deep1_scan(
            sc,
            rc,
            float(settings["deep1_timeout"]),
            int(settings["deep1_depth"]),
            int(settings["deep1_scans"]),
        ),
        name=f"deep1_scan_{sc}",
        log=logger,
    )
    try:
        best, scan_strategy, fast_ok, fast_result = await _await_fast_scan(
            sc=sc,
            fast_task=fast_task,
            deep1_task=deep1_task,
            trace=trace,
        )
        best, scan_strategy = await _await_deep1_scan(
            sc=sc,
            best=best,
            scan_strategy=scan_strategy,
            deep1_task=deep1_task,
            fast_ok=fast_ok,
            fast_result=fast_result,
            trace=trace,
        )
        return await _await_deep2_scan(
            sc=sc,
            rc=rc,
            best=best,
            scan_strategy=scan_strategy,
            settings=settings,
            trace=trace,
        )
    finally:
        await _cleanup_task(fast_task, "fast", trace)
        await _cleanup_task(deep1_task, "deep1", trace)


def _failure_result(
    *,
    best: dict[str, Any],
    scan_strategy: str,
    trace: Optional[list[str]],
    t0: float,
) -> dict[str, Any]:
    reason = str((best or {}).get("reason") or "share_read_failed")
    reason_code = str((best or {}).get("reason_code") or "").strip() or None
    err_obj = (best or {}).get("error") if isinstance(best, dict) else None
    if trace is not None:
        trace.append(f"evidence:fail:{reason_code or reason}")
    if reason_code in ("share115_rate_limited", "share115_temp_unavailable"):
        temp_unavailable = True
    else:
        temp_unavailable = _looks_temp_unavailable(reason)
    return {
        "ok": False,
        "reason": reason,
        "reason_code": reason_code,
        "error": err_obj if isinstance(err_obj, dict) else None,
        "temp_unavailable": bool(temp_unavailable),
        "elapsed_ms": _elapsed_ms(t0),
        "scan_strategy": scan_strategy,
    }


def _is_evidence_weak(best: dict[str, Any]) -> bool:
    title_probe = str(best.get("hint_name") or "").strip() or str(best.get("share_title") or "").strip() or str(best.get("filename") or "").strip()
    try:
        if not title_probe or _is_garbage_hint(title_probe):
            return True
        if len(title_probe) <= 2:
            return True
        return bool(best.get("fallback")) and int(best.get("video_count") or 0) == 0
    except (ValueError, TypeError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：证据弱化判断失败（已忽略） - title_probe={title_probe}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return False


def _success_result(best: dict[str, Any], *, sc: str, rc: str, scan_strategy: str, t0: float) -> dict[str, Any]:
    file_sig = ""
    try:
        file_sig = str(compute_share_file_sig(share_code=sc, receive_code=rc or None, best=best) or "")
    except (ValueError, TypeError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：分享文件签名计算失败（已忽略） - share_code={sc}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return {
        "ok": True,
        "best": best,
        "file_sig": file_sig,
        "temp_unavailable": False,
        "evidence_weak": bool(_is_evidence_weak(best)),
        "elapsed_ms": _elapsed_ms(t0),
        "scan_strategy": scan_strategy,
    }


__all__ = [
    "_cache_hit_result",
    "_elapsed_ms",
    "_failure_result",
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
    "logger",
]
