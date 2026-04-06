from __future__ import annotations

from typing import Any

from .models import ForwardSubscribePayload
from .notifications import notify_mediahelp
from .subscriptions_core import guess_media_type


def _build_notify_context(payload: ForwardSubscribePayload, media_type: str) -> dict[str, Any]:
    return {
        "year": getattr(payload, "year", None),
        "source_tag": getattr(payload, "source_tag", None),
        "source_label": getattr(payload, "source_label", None),
        "source_value": getattr(payload, "source_value", None),
        "media_type": media_type,
    }


class SubscriptionEvents:
    async def emit_success(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        media_type = str(kwargs.get("media_type") or guess_media_type(payload) or "")
        body = {**_build_notify_context(payload, media_type), **kwargs}
        if event == "already_subscribed":
            await notify_mediahelp("mediahelp_sub_already", body)
            return

        if event == "created":
            await notify_mediahelp("mediahelp_sub_created", body)
            return

        if event == "updated_seasons":
            await notify_mediahelp("mediahelp_sub_updated_seasons", body)

    async def emit_failure(self, event: str, payload: ForwardSubscribePayload, **kwargs: Any) -> None:
        if event not in {"invalid_tmdbid", "workflow_failed", "create_failed"}:
            return
        media_type = str(kwargs.get("media_type") or guess_media_type(payload) or "")
        await notify_mediahelp("mediahelp_sub_create_failed", {**_build_notify_context(payload, media_type), **kwargs})
