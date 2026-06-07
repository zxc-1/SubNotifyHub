# -*- coding: utf-8 -*-
"""Ingest monitor API endpoints.

Endpoints:
- GET /monitor/config - Get ingest monitor configuration
- PUT /monitor/config - Update ingest monitor configuration
- GET /monitor/logs - Get ingest monitor logs
- GET /monitor/logs/{log_id} - Get single monitor log detail
- GET /monitor/logs/pending - Get pending monitor logs
- POST /monitor/logs/{log_id}/merge - Merge versions
- POST /monitor/logs/{log_id}/keep_new - Keep new version
- POST /monitor/logs/{log_id}/keep_old - Keep old version
- POST /monitor/logs/{log_id}/ignore - Ignore monitor log
- POST /monitor/logs/batch - Batch process monitor logs
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from services.dedup.services.errors import ConfigPersistenceError

from ._schemas import (
    GetMonitorConfigResponse,
    GetMonitorLogDetailResponse,
    GetMonitorLogsPendingResponse,
    GetMonitorLogsResponse,
    MonitorLogActionResponse,
    MonitorLogBatchResponse,
    UpdateMonitorConfigResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["monitor"])


@router.get("/monitor/config", response_class=JSONResponse, response_model=GetMonitorConfigResponse)
async def get_monitor_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get ingest monitor configuration."""
    log_fetch(logger, "获取入库监控配置")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    config = await monitor.get_config()

    return _success_response(
        {
            "enabled": config.enabled,
            "strategy": config.strategy,
            "score_threshold": config.score_threshold,
        }
    )


@router.put("/monitor/config", response_class=JSONResponse, response_model=UpdateMonitorConfigResponse)
async def update_monitor_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Update ingest monitor configuration."""
    log_fetch(logger, "更新入库监控配置")

    body = await _json_object_or_error(request)

    from services.dedup import MonitorConfig, get_ingest_monitor

    monitor = get_ingest_monitor()
    config = MonitorConfig(
        enabled=body.get("enabled", False),
        strategy=body.get("strategy", "notify"),
        score_threshold=body.get("score_threshold", 0.8),
    )

    try:
        await monitor.update_config(config)
    except ConfigPersistenceError:
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.monitor.persist_failed", "入库监控配置未保存，请检查配置存储权限或磁盘状态"),
        )

    return _success_response(
        {
            "enabled": config.enabled,
            "strategy": config.strategy,
            "score_threshold": config.score_threshold,
            "message": "配置已更新",
        }
    )


@router.get("/monitor/logs", response_class=JSONResponse, response_model=GetMonitorLogsResponse)
async def get_monitor_logs(
    request: Request,
    limit: int = Query(50, ge=1, le=200, description="Number of logs to return"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get ingest monitor logs."""
    log_fetch(logger, f"获取入库监控日志 - limit={limit}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    logs = await monitor.get_logs(limit=limit)

    logs_data = []
    for log in logs:
        logs_data.append(
            {
                "log_id": log.log_id,
                "timestamp": log.timestamp,
                "file_path": log.file_path,
                "file_name": log.file_name,
                "media_id": log.media_id,
                "duplicate_of": log.duplicate_of,
                "new_score": log.new_score,
                "existing_score": log.existing_score,
                "action_taken": log.action_taken,
                "result": log.result,
            }
        )

    return _success_response(
        {
            "logs": logs_data,
            "total_count": len(logs_data),
        }
    )


@router.get("/monitor/logs/pending", response_class=JSONResponse, response_model=GetMonitorLogsPendingResponse)
async def get_pending_monitor_logs(
    request: Request,
    limit: int = Query(50, ge=1, le=200, description="返回数量限制"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get pending monitor logs.

    Requirements: 24.5
    """
    log_fetch(logger, f"获取待处理监控日志 - limit={limit}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    logs = await monitor.get_pending_logs(limit)

    return _success_response(
        {
            "items": [
                {
                    "log_id": log.log_id,
                    "timestamp": log.timestamp,
                    "file_path": log.file_path,
                    "file_name": log.file_name,
                    "media_id": log.media_id,
                    "duplicate_of": log.duplicate_of,
                    "new_score": log.new_score,
                    "existing_score": log.existing_score,
                    "result": log.result,
                }
                for log in logs
            ],
            "total_count": len(logs),
        }
    )


@router.get("/monitor/logs/{log_id}", response_class=JSONResponse, response_model=GetMonitorLogDetailResponse)
async def get_monitor_log_detail(
    request: Request,
    log_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get single monitor log detail.

    Requirements: 24.5
    """
    log_fetch(logger, f"获取监控日志详情 - log_id={log_id}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    log = await monitor.get_log_by_id(log_id)

    if log is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.log_not_found", f"日志记录 {log_id} 不存在"))

    return _success_response(
        {
            "log_id": log.log_id,
            "timestamp": log.timestamp,
            "file_path": log.file_path,
            "file_name": log.file_name,
            "media_id": log.media_id,
            "duplicate_of": log.duplicate_of,
            "new_score": log.new_score,
            "existing_score": log.existing_score,
            "action_taken": log.action_taken,
            "result": log.result,
        }
    )


@router.post("/monitor/logs/{log_id}/merge", response_class=JSONResponse, response_model=MonitorLogActionResponse)
async def merge_monitor_log_versions(
    request: Request,
    log_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Merge versions - keep both files.

    Requirements: 24.1
    """
    log_fetch(logger, f"合并版本 - log_id={log_id}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    result = await monitor.merge_versions(log_id)

    if not result.success:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.merge_failed", result.message))

    return _success_response(
        {
            "log_id": result.log_id,
            "action": result.action,
            "message": result.message,
            "old_status": result.old_status,
            "new_status": result.new_status,
            "affected_files": result.affected_files,
        }
    )


@router.post("/monitor/logs/{log_id}/keep_new", response_class=JSONResponse, response_model=MonitorLogActionResponse)
async def keep_new_version(
    request: Request,
    log_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Keep new version.

    Requirements: 24.2
    """
    log_fetch(logger, f"保留新版 - log_id={log_id}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    result = await monitor.keep_new(log_id)

    if not result.success:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.keep_new_failed", result.message))

    return _success_response(
        {
            "log_id": result.log_id,
            "action": result.action,
            "message": result.message,
            "old_status": result.old_status,
            "new_status": result.new_status,
            "affected_files": result.affected_files,
        }
    )


@router.post("/monitor/logs/{log_id}/keep_old", response_class=JSONResponse, response_model=MonitorLogActionResponse)
async def keep_old_version(
    request: Request,
    log_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Keep old version.

    Requirements: 24.3
    """
    log_fetch(logger, f"保留旧版 - log_id={log_id}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    result = await monitor.keep_old(log_id)

    if not result.success:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.keep_old_failed", result.message))

    return _success_response(
        {
            "log_id": result.log_id,
            "action": result.action,
            "message": result.message,
            "old_status": result.old_status,
            "new_status": result.new_status,
            "affected_files": result.affected_files,
        }
    )


@router.post("/monitor/logs/{log_id}/ignore", response_class=JSONResponse, response_model=MonitorLogActionResponse)
async def ignore_monitor_log(
    request: Request,
    log_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Ignore monitor log.

    Requirements: 24.4
    """
    log_fetch(logger, f"忽略记录 - log_id={log_id}")

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    result = await monitor.ignore_log(log_id)

    if not result.success:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.ignore_failed", result.message))

    return _success_response(
        {
            "log_id": result.log_id,
            "action": result.action,
            "message": result.message,
            "old_status": result.old_status,
            "new_status": result.new_status,
        }
    )


@router.post("/monitor/logs/batch", response_class=JSONResponse, response_model=MonitorLogBatchResponse)
async def batch_process_monitor_logs(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Batch process monitor logs.

    Requirements: 24.6
    """
    log_fetch(logger, "批量处理监控记录")

    body = await _json_object_or_error(request)
    log_ids = body.get("log_ids", [])
    action = body.get("action", "ignore")

    if not log_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_request", "log_ids 不能为空"))

    if action not in ("merge", "keep_new", "keep_old", "ignore"):
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_action", f"不支持的操作类型: {action}"))

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    result = await monitor.batch_process_logs(log_ids, action)

    return _success_response(
        {
            "success_count": result.success_count,
            "failed_count": result.failed_count,
            "results": [
                {
                    "log_id": r.log_id,
                    "success": r.success,
                    "action": r.action,
                    "message": r.message,
                    "old_status": r.old_status,
                    "new_status": r.new_status,
                }
                for r in result.results
            ],
        }
    )
