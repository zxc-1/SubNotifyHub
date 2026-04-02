from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from domain.models import NotificationContent

from .models import MediaHelpNotifyPayload


@dataclass(slots=True)
class MediaHelpBuildState:
    payload: MediaHelpNotifyPayload | None = None
    media_kind: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    template_name: str = ""
    title: str = ""
    subtitle: str = ""
    text: str = ""
    fanart_path: str = ""
    fanart_url: str = ""
    poster_path: str = ""
    poster_url: str = ""
    cover_url: str = ""
    event: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    ts: str | None = None
    builder: Callable[[dict[str, Any], str | None], list[str]] | None = None
    lines: list[str] = field(default_factory=list)
    media_key: str = ""
    content: NotificationContent | None = None
    skip_send: bool = False


__all__ = ["MediaHelpBuildState"]
