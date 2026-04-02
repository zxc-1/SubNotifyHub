from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def log_event(event: str, **fields: Any) -> None:
    biz.detail(event, **fields)
