from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

from .models import ForwardSubscribePayload
from .notifications import notify_mediahelp
from .subscriptions_core import guess_media_type

biz = get_biz_logger(__name__)


def _build_notify_context(payload: ForwardSubscribePayload, media_type: str) -> dict[str, Any]:
    return {
        "year": getattr(payload, "year", None),
        "source_tag": getattr(payload, "source_tag", None),
        "source_label": getattr(payload, "source_label", None),
        "source_value": getattr(payload, "source_value", None),
        "media_type": media_type,
    }


async def _notify_mediahelp_best_effort(event: str, body: dict[str, Any]) -> None:
    try:
        await notify_mediahelp(event, body)
    except (ValueError, TypeError, KeyError, RuntimeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：Forward 订阅事件通知失败（已忽略）。建议：请检查通知配置与下游可用性。",
            事件=event,
            原因=type(e).__name__,
        )


class SubscriptionEvents:
    async def emit_success(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        media_type = str(kwargs.get("media_type") or guess_media_type(payload) or "")
        body = {**_build_notify_context(payload, media_type), **kwargs}
        if event == "already_subscribed":
            await _notify_mediahelp_best_effort("mediahelp_sub_already", body)
            return

        if event == "created":
            await _notify_mediahelp_best_effort("mediahelp_sub_created", body)
            return

        if event == "updated_seasons":
            await _notify_mediahelp_best_effort("mediahelp_sub_updated_seasons", body)

    async def emit_failure(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        if event not in {"invalid_tmdbid", "workflow_failed", "create_failed"}:
            return
        media_type = str(kwargs.get("media_type") or guess_media_type(payload) or "")
        await _notify_mediahelp_best_effort("mediahelp_sub_create_failed", {**_build_notify_context(payload, media_type), **kwargs})
