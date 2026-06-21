from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

from core.dedup_key import compute_enqueue_dedup
from ports.contracts import WorkerPort
from ports.settings_provider import get_settings

from .ingest_emby_webhook_support import (
    decorate_payload_metadata,
    extract_item_fields,
    is_duplicate_before_enqueue,
    mark_dedup_after_success,
    observe_enqueue_latency,
    record_duplicate_dropped,
    record_recent_webhook_time,
    record_webhook_received,
    resolve_ingest_status,
    write_shadow_outbox,
)


@dataclass(frozen=True)
class IngestWebhookResult:
    status: str  # ACCEPTED | DUPLICATE | QUEUE_FULL | STOPPED | ERROR
    dedup_key: str = ""
    item_id: str = ""
    item_name: str = ""
    created_raw: str = ""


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

    record_webhook_received()

    item_id, item_name, created_raw = extract_item_fields(payload)
    shadow_payload = payload

    # Compute dedup key (shared semantics with worker/direct notifications)
    episode_strategy = getattr(get_settings(), "EPISODE_DEDUP_STRATEGY", "default")
    dedup_key, _, _ = compute_enqueue_dedup(payload, episode_strategy=episode_strategy)

    # IMPORTANT: do NOT mark dedup BEFORE enqueue succeeds.
    if dedup_key and deduper is not None:
        if is_duplicate_before_enqueue(deduper, dedup_key):
            record_duplicate_dropped()
            await write_shadow_outbox(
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

    payload = decorate_payload_metadata(payload)

    res = await worker.enqueue(payload)
    ok = bool(getattr(res, "ok", False))

    observe_enqueue_latency(t0)

    if ok and dedup_key and deduper is not None:
        mark_dedup_after_success(deduper, dedup_key)

    if ok:
        record_recent_webhook_time(ctx)

    st = resolve_ingest_status(res, ok=ok)

    await write_shadow_outbox(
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
