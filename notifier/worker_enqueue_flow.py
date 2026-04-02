from __future__ import annotations

import time
from typing import Any, Optional

from core.logging import get_biz_logger
from notifier.worker_types import NotifierWorkerState
from ports.worker import EnqueueResult, EnqueueStatus

biz = get_biz_logger(__name__)


def build_worker_state(worker, payload: Any) -> NotifierWorkerState:
    created_at = time.monotonic()
    trace_id, kind = worker._inherit_context(payload)
    envelope = worker._prepare_task_envelope(payload, trace_id=trace_id, kind=kind, created_at=created_at)
    dedup_key, event, media_sig = worker._attach_enqueue_dedup(envelope, payload, kind)
    return NotifierWorkerState(
        payload=payload,
        trace_id=trace_id,
        kind=kind,
        created_at=created_at,
        envelope=envelope,
        dedup_key=dedup_key,
        event=event,
        media_sig=media_sig,
    )


async def reserve_enqueue_dedup(worker, state: NotifierWorkerState) -> Optional[EnqueueResult]:
    return await worker._reserve_enqueue_dedup(
        key=state.dedup_key,
        event=state.event,
        media_sig=state.media_sig,
        payload=state.payload,
    )


async def persist_queue_entry(worker, state: NotifierWorkerState) -> tuple[EnqueueResult, bool]:
    envelope = state.envelope
    if envelope is None:
        raise RuntimeError("missing_task_envelope")
    return await worker._enqueue_with_backpressure(envelope)


async def finalize_enqueue_result(worker, state: NotifierWorkerState, *, success: bool) -> None:
    await worker._finalize_enqueue_dedup(state.dedup_key, success=success)


async def enqueue(worker, payload: Any) -> EnqueueResult:
    if worker._stopped:
        biz.warn("⚠️ 通知入队已拒绝：Worker 已停止，任务将被丢弃。建议先启动 Worker 再重试。", stage="enqueue", 原因="stopped")
        return EnqueueResult.fail(status=EnqueueStatus.STOPPED, reason="stopped")

    state = worker.build_worker_state(payload)
    with biz.entry(
        domain="通知Worker",
        action="入队",
        group_title="通知入队",
        task_kind=str(getattr(state, "kind", "") or ""),
        trace_id=str(getattr(state, "trace_id", "") or ""),
    ):
        biz.step("构建入队任务", i=1, total=4)
        biz.step("计算 dedup 签名", i=2, total=4)
        biz.step(
            "入队去重检查",
            i=3,
            total=4,
            dedup_key=str(getattr(state, "dedup_key", "") or ""),
            event=str(getattr(state, "event", "") or ""),
            media_sig=str(getattr(state, "media_sig", "") or ""),
        )
        duplicate_result = await worker.reserve_enqueue_dedup(state)
        if duplicate_result is not None:
            return duplicate_result

        biz.step("写入队列", i=4, total=4)
        success = False
        try:
            result, success = await worker.persist_queue_entry(state)
            return result
        finally:
            await worker.finalize_enqueue_result(state, success=success)
