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

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["notify"])


@router.get("/notify/config", response_class=JSONResponse)
async def get_notify_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get notification configuration."""
    log_fetch(logger, "获取通知配置")
    
    try:
        from services.dedup import get_dedup_notifier
        
        notifier = get_dedup_notifier()
        config = await notifier.get_config()
        
        return _success_response({
            "enabled": config.enabled,
            "on_scan_complete": config.on_scan_complete,
            "on_clean_complete": config.on_clean_complete,
            # Backward-compat alias (UI expects on_duplicate_found)
            "on_duplicate_found": bool(getattr(config, "on_duplicate_detected", False)),
        })
        
    except Exception as e:
        logger.fail(f"获取通知配置失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_NOTIFY_CONFIG_FAILED", str(e))
        )


@router.put("/notify/config", response_class=JSONResponse)
async def update_notify_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Update notification configuration."""
    log_fetch(logger, "更新通知配置")
    
    try:
        body = await request.json()
        
        from services.dedup import get_dedup_notifier, NotifyConfig
        
        notifier = get_dedup_notifier()
        on_dup = body.get("on_duplicate_found")
        if on_dup is None:
            on_dup = body.get("on_duplicate_detected", False)

        config = NotifyConfig(
            enabled=body.get("enabled", False),
            on_scan_complete=body.get("on_scan_complete", True),
            on_clean_complete=body.get("on_clean_complete", True),
            on_duplicate_detected=bool(on_dup),
            on_error=bool(body.get("on_error", True)),
        )
        
        await notifier.update_config(config)
        
        return _success_response({
            "enabled": config.enabled,
            "on_scan_complete": config.on_scan_complete,
            "on_clean_complete": config.on_clean_complete,
            "on_duplicate_found": config.on_duplicate_detected,
            "message": "通知配置已更新",
        })
        
    except Exception as e:
        logger.fail(f"更新通知配置失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("UPDATE_NOTIFY_CONFIG_FAILED", str(e))
        )
