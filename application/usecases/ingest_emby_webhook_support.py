from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, cast

from core.logging import get_biz_logger_adapter, get_trace_id
from core.metrics import metrics

logger = get_biz_logger_adapter(__name__)

_DEDUP_FAIL_OPEN_ERRORS = (ValueError, TypeError, AttributeError, RuntimeError, OSError)


def _inc_shadow_metric(name: str, labels: dict[str, str] | None = None) -> None:
    try:
        if labels is None:
            metrics.inc(name)
        else:
            metrics.inc(name, labels=labels)
    except (ValueError, TypeError, AttributeError):
        pass


def record_webhook_received() -> None:
    try:
        metrics.inc("webhook_received")
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_received, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def record_duplicate_dropped() -> None:
    try:
        metrics.inc("webhook_duplicate_dropped")
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_duplicate_dropped, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def observe_enqueue_latency(started_monotonic: float) -> None:
    try:
        metrics.observe("webhook_enqueue_ms", (time.monotonic() - started_monotonic) * 1000.0)
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_enqueue_ms, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def is_duplicate_before_enqueue(deduper: Any, dedup_key: str) -> bool:
    try:
        is_duplicate = getattr(deduper, "is_duplicate", None)
        return bool(is_duplicate and is_duplicate(dedup_key))
    except _DEDUP_FAIL_OPEN_ERRORS as e:
        logger.detail(f"去重检查失败（继续入队） - dedup_key={dedup_key}, 原因={type(e).__name__}")
        return False


def mark_dedup_after_success(deduper: Any, dedup_key: str) -> None:
    try:
        mark = getattr(deduper, "mark", None)
        if mark is not None:
            mark(dedup_key)
    except _DEDUP_FAIL_OPEN_ERRORS as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：去重标记失败（已忽略） - dedup_key={dedup_key}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def record_recent_webhook_time(ctx: Any) -> None:
    try:
        recent_times = getattr(ctx, "recent_webhook_times", None)
        if recent_times is not None:
            recent_times.append(datetime.now(timezone.utc).timestamp())
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：webhook 时间记录失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def extract_item_fields(payload: Any) -> tuple[str, str, str]:
    """Best-effort extraction for logs/metrics."""
    try:
        if isinstance(payload, dict):
            item = payload.get("Item") or payload.get("item") or {}
            if not isinstance(item, dict):
                item = {}
            item_id = str(item.get("Id") or item.get("id") or payload.get("ItemId") or payload.get("itemId") or "")
            item_name = str(item.get("Name") or item.get("name") or payload.get("ItemName") or payload.get("itemName") or "")
            created_raw = str(
                item.get("DateCreated")
                or item.get("DateAdded")
                or item.get("PremiereDate")
                or payload.get("DateCreated")
                or payload.get("DateAdded")
                or payload.get("PremiereDate")
                or ""
            )
            return item_id, item_name, created_raw
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        logger.detail(f"条目字段提取失败（返回空值） - 原因={type(e).__name__}")
    return "", "", ""


def decorate_payload_metadata(payload: Any) -> Any:
    """Attach trace/source metadata without mutating the caller payload."""
    if not isinstance(payload, dict):
        return payload
    try:
        cloned = dict(payload)
        cloned["_trace_id"] = str(get_trace_id() or "")
        cloned["_source"] = "emby"
        cloned["_kind"] = "webhook"
        return cloned
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：payload 元数据设置失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return payload


def resolve_ingest_status(result: Any, *, ok: bool) -> str:
    """Map worker enqueue result into stable ingest status tokens."""
    status_text = "ACCEPTED" if ok else "ERROR"
    try:
        status = getattr(result, "status", None)
        if status is None:
            return status_text
        raw = getattr(status, "value", status)
        normalized = str(raw).strip().lower()
        if "duplicate" in normalized:
            return "DUPLICATE"
        if "queue_full" in normalized:
            return "QUEUE_FULL"
        if "stopped" in normalized:
            return "STOPPED"
        if ok:
            return "ACCEPTED"
    except (ValueError, TypeError, AttributeError) as e:
        logger.detail(f"状态解析失败（使用默认值） - 原因={type(e).__name__}")
    return status_text


def _shadow_event_name(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    try:
        return str(payload.get("Event") or payload.get("event") or "")
    except (ValueError, TypeError, AttributeError):
        return ""


def _shadow_call_kwargs(
    *,
    payload: Any,
    dedup_key: str,
    item_id: str,
    item_name: str,
    ingest_status: str,
    enqueue_ok: bool,
    reason: str,
) -> dict[str, Any]:
    return {
        "payload": payload,
        "dedup_key": dedup_key,
        "item_id": item_id,
        "item_name": item_name,
        "ingest_status": ingest_status,
        "enqueue_ok": bool(enqueue_ok),
        "reason": str(reason or ""),
        "trace_id": str(get_trace_id() or ""),
        "source": "emby",
        "event_name": _shadow_event_name(payload),
    }


async def _record_shadow_outbox(store: Any, call_kwargs: dict[str, Any]) -> bool | None:
    record_async = getattr(store, "record_ingest_async", None)
    record_sync = getattr(store, "record_ingest", None)
    if not callable(record_async) and not callable(record_sync):
        return None
    if callable(record_async):
        record_async_fn = cast(Callable[..., Awaitable[Any]], record_async)
        return bool(await record_async_fn(**call_kwargs))
    return bool(await asyncio.to_thread(record_sync, **call_kwargs))


async def write_shadow_outbox(
    *,
    ctx: Any,
    payload: Any,
    dedup_key: str,
    item_id: str,
    item_name: str,
    ingest_status: str,
    enqueue_ok: bool,
    reason: str = "",
) -> None:
    """Best-effort shadow write for webhook ingress."""
    store = getattr(ctx, "webhook_outbox_shadow", None)
    if store is None:
        _inc_shadow_metric("webhook_outbox_shadow_write_skipped", labels={"reason": "store_missing"})
        return

    call_kwargs = _shadow_call_kwargs(
        payload=payload,
        dedup_key=dedup_key,
        item_id=item_id,
        item_name=item_name,
        ingest_status=ingest_status,
        enqueue_ok=enqueue_ok,
        reason=reason,
    )
    try:
        ok = await _record_shadow_outbox(store, call_kwargs)
    except Exception as e:
        _inc_shadow_metric("webhook_outbox_shadow_write_failed")
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：webhook shadow outbox 写入失败（已忽略） - 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return

    if ok is None:
        _inc_shadow_metric("webhook_outbox_shadow_write_skipped", labels={"reason": "store_api_missing"})
        return
    _inc_shadow_metric("webhook_outbox_shadow_write_ok" if ok else "webhook_outbox_shadow_write_failed")
