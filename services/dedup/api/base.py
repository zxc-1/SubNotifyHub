# -*- coding: utf-8 -*-
"""Base utilities for dedup API routes.

This package sits under `services/` historically, but it defines FastAPI route
helpers (presentation layer). It MUST NOT depend on `admin/*` to preserve clean
layering for the rest of the codebase.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

from core.logging.admin_ops import log_fetch, logger
from ports.settings_provider import get_settings


def get_admin_user(request: Request) -> str:
    """FastAPI dependency: require admin session."""
    user = getattr(request, "session", {}) and request.session.get("admin_logged_in")
    if user:
        return str(user)
    raise HTTPException(status_code=401, detail="UNAUTHORIZED")


def _success_response(data: Any, timestamp: Optional[str] = None) -> Dict[str, Any]:
    return {
        "success": True,
        "data": data,
        "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
    }


def _error_response(code: str, message: str) -> Dict[str, Any]:
    return {
        "success": False,
        "error": {"code": code, "message": message},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


async def _json_object_or_error(request: Request) -> Dict[str, Any]:
    """Read a JSON object body for handlers that access ``body.get(...)``.

    FastAPI accepts valid JSON arrays/strings/numbers. Those are not object
    payloads for these endpoints and must not fall through to AttributeError.
    """
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON_OBJECT_REQUIRED")
    return body


__all__ = [
    "logger",
    "log_fetch",
    "get_settings",
    "get_admin_user",
    "_success_response",
    "_error_response",
    "_json_object_or_error",
]
