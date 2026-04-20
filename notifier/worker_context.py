from __future__ import annotations

import time
from typing import Any

from core.logging import get_biz_logger, get_kind, get_trace_id
from domain.models import NotificationContent
from notifier.dedup_key import compute_enqueue_dedup
from notifier.worker_types import NotifierWorkerState, TaskEnvelope
from settings.runtime import get_settings

biz = get_biz_logger(__name__)


def inherit_context(payload: Any) -> tuple[str, str]:
    """Derive (trace_id, kind) for this task."""
    tid = ""
    kind = ""
    if isinstance(payload, dict):
        tid = str(payload.get("_trace_id") or "")
        kind = str(payload.get("_kind") or "")
    if not tid:
        tid = str(get_trace_id() or "")
    if not kind:
        kind = str(get_kind() or "")
    return tid, kind


def prepare_task_envelope(
    payload: Any,
    *,
    trace_id: str,
    kind: str,
    created_at: float,
) -> TaskEnvelope:
    if isinstance(payload, dict):
        payload.setdefault("_trace_id", trace_id)
        payload.setdefault("_kind", kind)
    return TaskEnvelope(payload=payload, trace_id=trace_id, kind=kind, created_at=created_at)


def first_payload_line(payload: Any) -> str:
    if not isinstance(payload, NotificationContent) or not getattr(payload, "text", None):
        return ""
    first = (str(getattr(payload, "text", "") or "").splitlines()[0]).strip()
    return first[:120] + "…" if len(first) > 120 else first


def attach_enqueue_dedup(env: TaskEnvelope, payload: Any, kind: str) -> tuple[str, str, str]:
    key = ""
    event = ""
    media_sig = ""
    try:
        key, event, media_sig = compute_enqueue_dedup(
            payload,
            episode_strategy=str(get_settings().EPISODE_DEDUP_STRATEGY or "default"),
        )
    except (ValueError, TypeError, AttributeError, KeyError):
        biz.warn(
            "⚠️ 构建入队去重键失败：payload 格式异常或缺少必要字段，任务将继续入队但可能产生重复通知。建议检查上游事件 payload 字段与类型。",
            payload_type=type(payload).__name__,
            reason="enqueue_dedup_key_build_failed",
        )
    env.dedup_key = str(key or "")
    env.media_sig = str(media_sig or "")
    env.event = str(event or "")
    try:
        if key and isinstance(payload, NotificationContent):
            biz.detail(
                "dedup_key 已构建",
                kind=kind,
                event=event,
                media_sig=media_sig,
                key=key,
                first=first_payload_line(payload),
            )
    except (AttributeError, TypeError, IndexError):
        pass
    return key, event, media_sig


def build_worker_state(payload: Any) -> NotifierWorkerState:
    created_at = time.monotonic()
    trace_id, kind = inherit_context(payload)
    envelope = prepare_task_envelope(payload, trace_id=trace_id, kind=kind, created_at=created_at)
    dedup_key, event, media_sig = attach_enqueue_dedup(envelope, payload, kind)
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
