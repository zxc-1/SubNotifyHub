from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional, cast

from core.dedup_key import compute_enqueue_dedup
from core.logging import get_biz_logger_adapter, get_trace_id
from core.metrics import metrics
from ports.contracts import WorkerPort
from ports.settings_provider import get_settings

logger = get_biz_logger_adapter(__name__)


@dataclass(frozen=True)
class IngestWebhookResult:
    status: str  # ACCEPTED | DUPLICATE | QUEUE_FULL | STOPPED | ERROR
    dedup_key: str = ""
    item_id: str = ""
    item_name: str = ""
    created_raw: str = ""


def _extract_item_fields(payload: Any) -> tuple[str, str, str]:
    """Best-effort extraction for logs/metrics."""
    try:
        if isinstance(payload, dict):
            item = payload.get("Item") or payload.get("item") or {}
            if not isinstance(item, dict):
                item = {}
            item_id = str(item.get("Id") or item.get("id") or "")
            item_name = str(item.get("Name") or item.get("name") or "")
            created_raw = str(item.get("DateCreated") or item.get("DateAdded") or item.get("PremiereDate") or "")
            if not item_id:
                item_id = str(payload.get("ItemId") or payload.get("itemId") or "")
            if not item_name:
                item_name = str(payload.get("ItemName") or payload.get("itemName") or "")
            if not created_raw:
                created_raw = str(
                    payload.get("DateCreated")
                    or payload.get("dateCreated")
                    or payload.get("DateAdded")
                    or payload.get("dateAdded")
                    or payload.get("PremiereDate")
                    or payload.get("premiereDate")
                    or ""
                )
            return item_id, item_name, created_raw
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        logger.detail(f"条目字段提取失败（返回空值） - 原因={type(e).__name__}")
    return "", "", ""


async def _write_shadow_outbox(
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
    """Best-effort shadow write for webhook ingress.

    Must never break the main ingestion flow.
    """
    store = getattr(ctx, "webhook_outbox_shadow", None)
    if store is None:
        try:
            metrics.inc("webhook_outbox_shadow_write_skipped", labels={"reason": "store_missing"})
        except (ValueError, TypeError, AttributeError):
            pass
        return

    event_name = ""
    if isinstance(payload, dict):
        try:
            event_name = str(payload.get("Event") or payload.get("event") or "")
        except (ValueError, TypeError, AttributeError):
            event_name = ""

    call_kwargs = {
        "payload": payload,
        "dedup_key": dedup_key,
        "item_id": item_id,
        "item_name": item_name,
        "ingest_status": ingest_status,
        "enqueue_ok": bool(enqueue_ok),
        "reason": str(reason or ""),
        "trace_id": str(get_trace_id() or ""),
        "source": "emby",
        "event_name": event_name,
    }

    record_async = getattr(store, "record_ingest_async", None)
    record_sync = getattr(store, "record_ingest", None)
    if not callable(record_async) and not callable(record_sync):
        try:
            metrics.inc("webhook_outbox_shadow_write_skipped", labels={"reason": "store_api_missing"})
        except (ValueError, TypeError, AttributeError):
            pass
        return

    try:
        if callable(record_async):
            record_async_fn = cast(Callable[..., Awaitable[Any]], record_async)
            ok = bool(await record_async_fn(**call_kwargs))
        else:
            ok = bool(await asyncio.to_thread(record_sync, **call_kwargs))
    except Exception as e:
        try:
            metrics.inc("webhook_outbox_shadow_write_failed")
        except (ValueError, TypeError, AttributeError):
            pass
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：webhook shadow outbox 写入失败（已忽略） - 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return

    try:
        metrics.inc("webhook_outbox_shadow_write_ok" if ok else "webhook_outbox_shadow_write_failed")
    except (ValueError, TypeError, AttributeError):
        pass


async def ingest_emby_webhook(  # noqa: C901  # modularity: ignore
    payload: Any,
    *,
    ctx: Any,
    worker: WorkerPort,
    deduper: Any = None,
    started_monotonic: Optional[float] = None,
) -> IngestWebhookResult:
    """Validate/dedup/enqueue an Emby webhook payload.

    The API layer should only:
      - verify request signature
      - parse JSON
      - fetch ctx/worker
      - call this usecase and map result to HTTP response
    """
    t0 = started_monotonic if started_monotonic is not None else time.monotonic()

    # webhook-level metrics (worker.enqueue() records enqueue_* metrics)
    try:
        metrics.inc("webhook_received")
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_received, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    item_id, item_name, created_raw = _extract_item_fields(payload)
    shadow_payload = payload

    # Compute dedup key (shared semantics with worker/direct notifications)
    episode_strategy = getattr(get_settings(), "EPISODE_DEDUP_STRATEGY", "default")
    dedup_key, _, _ = compute_enqueue_dedup(payload, episode_strategy=episode_strategy)

    # IMPORTANT: do NOT mark dedup BEFORE enqueue succeeds.
    if dedup_key and deduper is not None:
        try:
            if getattr(deduper, "is_duplicate", None) and deduper.is_duplicate(dedup_key):
                try:
                    metrics.inc("webhook_duplicate_dropped")
                except (ValueError, TypeError, AttributeError) as e:
                    logger.warn_once(
                        f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_duplicate_dropped, 原因={type(e).__name__}。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    )
                await _write_shadow_outbox(
                    ctx=ctx,
                    payload=shadow_payload,
                    dedup_key=dedup_key,
                    item_id=item_id,
                    item_name=item_name,
                    ingest_status="DUPLICATE",
                    enqueue_ok=False,
                    reason="dedup_hit_before_enqueue",
                )
                return IngestWebhookResult(
                    status="DUPLICATE",
                    dedup_key=dedup_key,
                    item_id=item_id,
                    item_name=item_name,
                    created_raw=created_raw,
                )
        except (ValueError, TypeError, AttributeError, RuntimeError, OSError) as e:
            # If dedup check fails, proceed with enqueue (fail-open).
            logger.detail(f"去重检查失败（继续入队） - dedup_key={dedup_key}, 原因={type(e).__name__}")

    # Ensure trace_id is passed downstream for queue processing logs.
    if isinstance(payload, dict):
        try:
            payload = dict(payload)
            payload.setdefault("_trace_id", get_trace_id())
            payload.setdefault("_source", "emby")
            payload.setdefault("_kind", "webhook")
        except (ValueError, TypeError, AttributeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：payload 元数据设置失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    res = await worker.enqueue(payload)
    ok = bool(getattr(res, "ok", False))

    try:
        metrics.observe("webhook_enqueue_ms", (time.monotonic() - t0) * 1000.0)
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：指标记录失败（已忽略） - metric=webhook_enqueue_ms, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    if ok and dedup_key and deduper is not None:
        try:
            if getattr(deduper, "mark", None):
                deduper.mark(dedup_key)
        except (ValueError, TypeError, AttributeError, RuntimeError, OSError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：去重标记失败（已忽略） - dedup_key={dedup_key}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    if ok:
        # Record recent webhook time for health/debug counters.
        try:
            dq = getattr(ctx, "recent_webhook_times", None)
            if dq is not None:
                dq.append(datetime.now(timezone.utc).timestamp())
        except (ValueError, TypeError, AttributeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：webhook 时间记录失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    st = "ACCEPTED" if ok else "ERROR"
    try:
        status = getattr(res, "status", None)
        if status is not None:
            # EnqueueStatus is a str Enum. `str(enum_member)` is usually
            # like "EnqueueStatus.QUEUE_FULL" which does NOT contain the
            # desired lowercase tokens. Prefer .value when available and
            # normalize to lowercase for robust matching.
            raw = getattr(status, "value", status)
            s = str(raw).strip().lower()
            if "duplicate" in s:
                st = "DUPLICATE"
            elif "queue_full" in s:
                st = "QUEUE_FULL"
            elif "stopped" in s:
                st = "STOPPED"
            elif ok:
                st = "ACCEPTED"
    except (ValueError, TypeError, AttributeError) as e:
        logger.detail(f"状态解析失败（使用默认值） - 原因={type(e).__name__}")

    await _write_shadow_outbox(
        ctx=ctx,
        payload=shadow_payload,
        dedup_key=dedup_key,
        item_id=item_id,
        item_name=item_name,
        ingest_status=st,
        enqueue_ok=ok,
        reason=str(getattr(res, "reason", "") or ""),
    )

    return IngestWebhookResult(
        status=st,
        dedup_key=dedup_key,
        item_id=item_id,
        item_name=item_name,
        created_raw=created_raw,
    )
