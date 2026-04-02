from __future__ import annotations

from fastapi import HTTPException

from .config import get_forward_bridge_enabled


def ensure_enabled() -> None:
    """FastAPI dependency: reject requests when forward-bridge is disabled."""
    if not bool(get_forward_bridge_enabled()):
        raise HTTPException(status_code=503, detail="forward bridge disabled")
