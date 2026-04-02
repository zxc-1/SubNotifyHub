from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class MediaHelpNotifyPayload(BaseModel):
    """Payload forwarded from MediaHelp/Forward."""

    event: str = ""
    ts: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)


__all__ = ["MediaHelpNotifyPayload"]
