from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from domain.models import NotificationContent

from .types import FormattedText, PhotoBytes


@dataclass(slots=True)
class TelegramImageFetchState:
    url: str = ""
    url_norm: str = ""
    kind: str = ""
    status_code: int | None = None
    photo: PhotoBytes | None = None
    skip_reason: str = ""
    photo_bytes: PhotoBytes | None = None
    skipped: bool = False
    direct_sent: bool = False
    content_type: str = ""
    error: Any = None


@dataclass(slots=True)
class TelegramSendContext:
    content: NotificationContent | None = None
    formatted_text: FormattedText | None = None
    chunks: list[str] = field(default_factory=list)
    image_candidates: list[Any] = field(default_factory=list)
    caption_entities: list[dict] | None = None
    send_mode: str = ""
    emby_host: str = ""
    transport: Any = None
    sent_via: str = ""
    fallback_reason: str = ""
    metrics_tags: dict[str, Any] = field(default_factory=dict)
    image_state: TelegramImageFetchState | None = None


__all__ = ["TelegramImageFetchState", "TelegramSendContext"]
