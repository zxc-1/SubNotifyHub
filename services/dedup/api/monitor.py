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

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from services.dedup.services.errors import ConfigPersistenceError, MonitorLogLoadError, MonitorPersistenceError
from services.dedup.services.group_media_enrichment import path_media_lookup_id
from services.dedup.services.ingest_monitor import monitor_log_decided_by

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

_VALID_MONITOR_STRATEGIES = {"notify", "merge", "keep_best", "pending"}
_VALID_BOOL_STRINGS = {"1", "true", "yes", "on", "0", "false", "no", "off"}
# 监控日志时间窗（相对当前时间），与前端时间轴的 24h / 7d / 30d 切换一一对应。
_MONITOR_LOG_RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
# MonitorLog.result 的全部取值
_VALID_MONITOR_LOG_RESULTS = frozenset({"detected", "pending", "merged", "kept_new", "kept_existing", "ignored"})


def _monitor_persist_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.monitor.persist_failed", "入库监控操作未保存，请检查监控日志存储权限或磁盘状态"),
    )


def _monitor_logs_load_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.monitor.logs_load_failed", "入库监控日志读取失败，请检查监控日志存储权限或文件内容"),
    )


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
    strategy = body.get("strategy", "notify")
    if strategy not in _VALID_MONITOR_STRATEGIES:
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_strategy", "入库监控策略无效"))

    score_threshold = body.get("score_threshold", 0.8)
    if isinstance(score_threshold, bool) or not isinstance(score_threshold, (int, float)) or not 0 <= float(score_threshold) <= 1:
        return JSONResponse(
            status_code=400,
            content=_error_response("dedup.monitor.invalid_score_threshold", "入库监控评分阈值必须是 0 到 1 之间的数字"),
        )

    raw_enabled = body.get("enabled", False)
    if isinstance(raw_enabled, str) and raw_enabled.strip().lower() not in _VALID_BOOL_STRINGS:
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_enabled", "入库监控启用状态必须是布尔值"))

    config = MonitorConfig(
        enabled=parse_bool_flag(raw_enabled, default=False),
        strategy=strategy,
        score_threshold=float(score_threshold),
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


def _monitor_log_payload(log: Any, *, with_action: bool = True) -> Dict[str, Any]:
    """读日志接口的单条输出；``media_lookup_id`` / ``decided_by`` 是派生字段，不落库。"""
    payload: Dict[str, Any] = {
        "log_id": log.log_id,
        "timestamp": log.timestamp,
        "file_path": log.file_path,
        "file_name": log.file_name,
        "media_id": log.media_id,
        "duplicate_of": log.duplicate_of,
        "new_score": log.new_score,
        "existing_score": log.existing_score,
    }
    if with_action:
        payload["action_taken"] = log.action_taken
    payload["result"] = log.result
    payload["media_lookup_id"] = path_media_lookup_id(log.file_path, provider_tmdb_id=log.media_id)
    payload["decided_by"] = monitor_log_decided_by(log)
    return payload


def _monitor_log_since_or_response(time_range: Optional[str]) -> Optional[datetime] | JSONResponse:
    if time_range is None:
        return None
    window = _MONITOR_LOG_RANGES.get(time_range)
    if window is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_range", "入库监控时间范围无效，仅支持 24h、7d、30d"))
    return datetime.now(timezone.utc) - window


def _monitor_log_results_or_response(results: Optional[List[str]]) -> Optional[frozenset[str]] | JSONResponse:
    if results is None:
        return None
    if any(value not in _VALID_MONITOR_LOG_RESULTS for value in results):
        return JSONResponse(
            status_code=400,
            content=_error_response("dedup.monitor.invalid_result", "入库监控结果筛选无效，仅支持 detected、pending、merged、kept_new、kept_existing、ignored"),
        )
    return frozenset(results)


@router.get("/monitor/logs", response_class=JSONResponse, response_model=GetMonitorLogsResponse)
async def get_monitor_logs(
    request: Request,
    limit: int = Query(50, ge=1, le=200, description="Number of logs to return"),
    time_range: Optional[str] = Query(None, alias="range", description="Time window relative to now: 24h | 7d | 30d"),
    results: Annotated[Optional[List[str]], Query(alias="result", description="只返回这些结果的日志（可重复），取值见 MonitorLog.result")] = None,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get ingest monitor logs. 先按时间窗与结果过滤再截断，``total_count`` 是截断前的数量。"""
    log_fetch(logger, f"获取入库监控日志 - limit={limit} 时间范围={time_range or '全部'} 结果={','.join(results) if results else '全部'}")

    since = _monitor_log_since_or_response(time_range)
    if isinstance(since, JSONResponse):
        return since
    result_filter = _monitor_log_results_or_response(results)
    if isinstance(result_filter, JSONResponse):
        return result_filter

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    try:
        logs, total_count = await monitor.get_log_page(limit=limit, since=since, results=result_filter, fail_fast=True)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()

    return _success_response({"logs": [_monitor_log_payload(log) for log in logs], "total_count": total_count})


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
    try:
        logs = await monitor.get_pending_logs(limit, fail_fast=True)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()

    return _success_response(
        {
            "items": [_monitor_log_payload(log, with_action=False) for log in logs],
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
    try:
        log = await monitor.get_log_by_id(log_id, fail_fast=True)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()

    if log is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.monitor.log_not_found", f"日志记录 {log_id} 不存在"))

    return _success_response(_monitor_log_payload(log))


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
    try:
        result = await monitor.merge_versions(log_id)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()
    except MonitorPersistenceError:
        return _monitor_persist_failed_response()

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
    try:
        result = await monitor.keep_new(log_id)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()
    except MonitorPersistenceError:
        return _monitor_persist_failed_response()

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
    try:
        result = await monitor.keep_old(log_id)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()
    except MonitorPersistenceError:
        return _monitor_persist_failed_response()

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
    try:
        result = await monitor.ignore_log(log_id)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()
    except MonitorPersistenceError:
        return _monitor_persist_failed_response()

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

    if not isinstance(log_ids, list) or not log_ids or any(not isinstance(log_id, str) or not log_id.strip() for log_id in log_ids):
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_request", "log_ids 不能为空"))

    if action not in ("merge", "keep_new", "keep_old", "ignore"):
        return JSONResponse(status_code=400, content=_error_response("dedup.monitor.invalid_action", f"不支持的操作类型: {action}"))

    from services.dedup import get_ingest_monitor

    monitor = get_ingest_monitor()
    try:
        result = await monitor.batch_process_logs(log_ids, action)
    except MonitorLogLoadError:
        return _monitor_logs_load_failed_response()
    except MonitorPersistenceError:
        return _monitor_persist_failed_response()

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
