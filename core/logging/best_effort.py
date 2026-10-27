from __future__ import annotations

import logging
import sys
from dataclasses import asdict, is_dataclass
from typing import Any, Mapping, Optional

from .bizlog import _throttle_allow, is_detail_enabled
from .bizlogger_adapter import BizLoggerAdapter, _prefix_if_needed
from .callsite import resolve_callsite
from .logctx import get_req_method, get_req_path, get_trace_id


def best_effort_log(
    logger: BizLoggerAdapter,
    message: str,
    *,
    throttle_key: Optional[str] = None,
    throttle_seconds: int = 60,
    extra: Optional[Mapping[str, Any]] = None,
    exc_info: bool = True,
    **fields: Any,
) -> None:
    """Log a best-effort failure with sane defaults.

    Used for dashboard/admin endpoints where we intentionally degrade instead of
    failing hard. This helper ensures we always log with trace_id and request
    context, and prevents log spam via throttling.

    Args:
        logger: BizLoggerAdapter
        message: log message (human readable)
        throttle_key: if set, throttle by this key for ``throttle_seconds``
        throttle_seconds: throttle window seconds
        extra: extra kv fields
        exc_info: include exception stack when called from except
    """
    try:
        key = throttle_key or f"best_effort:{message}"
        if throttle_seconds and (not _throttle_allow(key, seconds=int(throttle_seconds))):
            return
        kv = dict(fields)
        kv.update(dict(extra or {}))
        degraded = kv.pop("degraded", None)
        if isinstance(degraded, Mapping):
            degraded = dict(degraded)
        elif degraded is not None and is_dataclass(degraded):
            degraded = asdict(degraded)
        elif degraded is not None:
            attrs = ("source", "reason", "recovered_by", "impact_scope")
            if all(hasattr(degraded, attr) for attr in attrs):
                degraded = {
                    "source": getattr(degraded, "source", None),
                    "reason": getattr(degraded, "reason", None),
                    "recovered_by": getattr(degraded, "recovered_by", None),
                    "impact_scope": getattr(degraded, "impact_scope", None),
                }

        if isinstance(degraded, Mapping):
            kv.setdefault("degraded_source", degraded.get("source"))
            kv.setdefault("degraded_reason", degraded.get("reason"))
            kv.setdefault("degraded_recovered_by", degraded.get("recovered_by"))
            kv.setdefault("degraded_scope", degraded.get("impact_scope"))
        kv.setdefault("trace_id", get_trace_id())
        kv.setdefault("req_path", get_req_path())
        kv.setdefault("req_method", get_req_method())
        log_extra = dict(getattr(logger, "extra", {}) or {})
        log_extra.update(kv)

        # 重要：best-effort 也必须可观测，避免“静默吞没”。
        # - 当 BIZ_DETAIL=1 时，输出 detail（含更多上下文）
        # - 否则至少输出 warning，默认日志级别下也能看到问题
        # 位置列指向调用 best_effort_log 的业务代码，而不是本函数。
        stacklevel, callsite_module = resolve_callsite(sys._getframe())
        if callsite_module:
            log_extra["_callsite_module"] = callsite_module
        if is_detail_enabled():
            log_extra.setdefault("kind", "detail")
            logger.logger.log(logging.INFO, message, exc_info=exc_info, extra=log_extra, stacklevel=stacklevel)
        else:
            log_extra.setdefault("kind", "warn")
            logger.logger.warning(_prefix_if_needed(message, "⚠️ "), exc_info=exc_info, extra=log_extra, stacklevel=stacklevel)
    except Exception:
        # never break caller
        return
