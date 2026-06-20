# -*- coding: utf-8 -*-
"""Notification config API endpoints.

Endpoints:
- GET /notify/config - Get notification configuration
- PUT /notify/config - Update notification configuration
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from services.dedup.services.errors import NotifyConfigLoadError, NotifyPersistenceError

from ._schemas import GetNotifyConfigResponse, UpdateNotifyConfigResponse
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["notify"])

_TRUE_BOOL_VALUES = {"1", "true", "yes", "on"}
_FALSE_BOOL_VALUES = {"0", "false", "no", "off"}


def _notify_persist_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.notify.persist_failed", "通知配置未保存，请检查配置存储权限或磁盘状态"),
    )


def _notify_config_load_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.notify.config_load_failed", "通知配置读取失败，请检查配置文件格式或文件权限"),
    )


def _notify_invalid_bool_response(field: str) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.notify.invalid_bool_field", f"通知配置字段 {field} 必须是布尔值"),
    )


def _parse_notify_bool_field(body: Dict[str, Any], field: str, default: bool) -> bool | JSONResponse:
    if field not in body:
        return default
    value = body.get(field)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text and text not in _TRUE_BOOL_VALUES and text not in _FALSE_BOOL_VALUES:
            return _notify_invalid_bool_response(field)
    else:
        return _notify_invalid_bool_response(field)
    return parse_bool_flag(value, default=default)


@router.get("/notify/config", response_class=JSONResponse, response_model=GetNotifyConfigResponse)
async def get_notify_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get notification configuration."""
    log_fetch(logger, "获取通知配置")

    from services.dedup import get_dedup_notifier

    notifier = get_dedup_notifier()
    try:
        config = await notifier.get_config()
    except (NotifyConfigLoadError, OSError):
        return _notify_config_load_failed_response()

    return _success_response(
        {
            "enabled": config.enabled,
            "on_scan_complete": config.on_scan_complete,
            "on_clean_complete": config.on_clean_complete,
            # Backward-compat alias (UI expects on_duplicate_found)
            "on_duplicate_found": bool(getattr(config, "on_duplicate_detected", False)),
            "on_error": config.on_error,
        }
    )


@router.put("/notify/config", response_class=JSONResponse, response_model=UpdateNotifyConfigResponse)
async def update_notify_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Update notification configuration."""
    log_fetch(logger, "更新通知配置")

    body = await _json_object_or_error(request)

    from services.dedup import NotifyConfig, get_dedup_notifier

    notifier = get_dedup_notifier()
    get_existing_config = getattr(notifier, "get_config", None)
    try:
        existing = await get_existing_config() if callable(get_existing_config) else NotifyConfig()
    except (NotifyConfigLoadError, OSError):
        return _notify_config_load_failed_response()

    enabled = _parse_notify_bool_field(body, "enabled", existing.enabled)
    if isinstance(enabled, JSONResponse):
        return enabled
    on_scan_complete = _parse_notify_bool_field(body, "on_scan_complete", existing.on_scan_complete)
    if isinstance(on_scan_complete, JSONResponse):
        return on_scan_complete
    on_clean_complete = _parse_notify_bool_field(body, "on_clean_complete", existing.on_clean_complete)
    if isinstance(on_clean_complete, JSONResponse):
        return on_clean_complete
    on_error = _parse_notify_bool_field(body, "on_error", existing.on_error)
    if isinstance(on_error, JSONResponse):
        return on_error

    if "on_duplicate_found" in body:
        on_dup = _parse_notify_bool_field(body, "on_duplicate_found", existing.on_duplicate_detected)
    elif "on_duplicate_detected" in body:
        on_dup = _parse_notify_bool_field(body, "on_duplicate_detected", existing.on_duplicate_detected)
    else:
        on_dup = existing.on_duplicate_detected
    if isinstance(on_dup, JSONResponse):
        return on_dup

    config = NotifyConfig(
        enabled=enabled,
        on_scan_complete=on_scan_complete,
        on_clean_complete=on_clean_complete,
        on_duplicate_detected=on_dup,
        on_error=on_error,
        quiet_hours_start=existing.quiet_hours_start,
        quiet_hours_end=existing.quiet_hours_end,
    )

    try:
        await notifier.update_config(config)
    except (NotifyPersistenceError, OSError):
        return _notify_persist_failed_response()

    return _success_response(
        {
            "enabled": config.enabled,
            "on_scan_complete": config.on_scan_complete,
            "on_clean_complete": config.on_clean_complete,
            "on_duplicate_found": config.on_duplicate_detected,
            "on_error": config.on_error,
            "message": "通知配置已更新",
        }
    )
