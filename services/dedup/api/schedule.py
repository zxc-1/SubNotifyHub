# -*- coding: utf-8 -*-
"""Schedule API endpoints (Admin UI).

Notes
-----
The underlying scheduler implementation is :
    services.dedup.services.scheduler.DedupScheduler

That scheduler currently supports a single schedule (cron or interval) which
can run scan, and optionally auto-clean after scan.

However, the dedup admin UI expects a slightly different schema
("scan_cron" + "clean_cron"). To keep the UI stable, this API layer maps the
UI schema to the actual scheduler fields:

- scan_cron  -> ScheduleConfig.cron_expression
- clean_enabled -> ScheduleConfig.auto_clean
- clean_cron is accepted/returned for compatibility, but the current scheduler
  does not support an independent clean-only cron. (We keep it as a no-op.)

After Batch 9 / H1b, the scheduler's ``get_config`` / ``get_status`` /
``update_config`` are async (走 ConfigStore 持久化, 与 IngestMonitor 同风格)。
This API layer awaits them.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from services.dedup.services.errors import ConfigPersistenceError, ScheduleConfigLoadError

from ._schemas import (
    GetScheduleConfigResponse,
    GetScheduleStatusResponse,
    TriggerScheduleResponse,
    UpdateScheduleConfigResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["schedule"])

_TRUE_BOOL_VALUES = {"1", "true", "yes", "on"}
_FALSE_BOOL_VALUES = {"0", "false", "no", "off"}


def _coalesce_str(*values: Optional[str], default: str = "") -> str:
    for v in values:
        if isinstance(v, str) and v.strip() != "":
            return v
    return default


def _schedule_invalid_bool_response(field: str) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.schedule.invalid_bool_field", f"定时任务配置字段 {field} 必须是布尔值"),
    )


def _parse_schedule_bool_field(body: Dict[str, Any], field: str, default: bool) -> bool | JSONResponse:
    if field not in body:
        return default
    value = body.get(field)
    if isinstance(value, str):
        text = value.strip().lower()
        if text and text not in _TRUE_BOOL_VALUES and text not in _FALSE_BOOL_VALUES:
            return _schedule_invalid_bool_response(field)
    return parse_bool_flag(value, default=default)


@router.get("/schedule/config", response_class=JSONResponse, response_model=GetScheduleConfigResponse)
async def get_schedule_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get schedule configuration."""
    log_fetch(logger, "获取定时任务配置")

    from services.dedup import get_scheduler

    scheduler = get_scheduler()
    try:
        config = await scheduler.get_config()
    except ScheduleConfigLoadError:
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.schedule.config_load_failed", "定时任务配置读取失败，请检查配置存储权限或文件内容"),
        )

    # UI expects these names
    scan_cron = _coalesce_str(getattr(config, "cron_expression", None), default="0 3 * * *")
    clean_enabled = bool(getattr(config, "auto_clean", False))
    use_incremental = bool(getattr(config, "use_incremental", True))

    # clean_cron not supported by current scheduler; keep for UI compatibility
    clean_cron = ""

    return _success_response(
        {
            "enabled": bool(getattr(config, "enabled", False)),
            "scan_cron": scan_cron,
            "clean_enabled": clean_enabled,
            "clean_cron": clean_cron,
            "use_incremental": use_incremental,
        }
    )


@router.put("/schedule/config", response_class=JSONResponse, response_model=UpdateScheduleConfigResponse)
async def update_schedule_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Update schedule configuration."""
    log_fetch(logger, "更新定时任务配置")

    body = await _json_object_or_error(request)

    from services.dedup import ScheduleConfig, get_scheduler

    scheduler = get_scheduler()
    try:
        old = await scheduler.get_config()
    except ScheduleConfigLoadError:
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.schedule.config_load_failed", "定时任务配置读取失败，请检查配置存储权限或文件内容"),
        )

    old_enabled = parse_bool_flag(getattr(old, "enabled", False), default=False)
    enabled = _parse_schedule_bool_field(body, "enabled", old_enabled)
    if isinstance(enabled, JSONResponse):
        return enabled
    if "scan_cron" in body and not isinstance(body.get("scan_cron"), str):
        return JSONResponse(status_code=400, content=_error_response("dedup.schedule.invalid_scan_cron", "scan_cron 必须是字符串"))
    scan_cron = _coalesce_str(body.get("scan_cron"), getattr(old, "cron_expression", None), default="0 3 * * *")
    old_clean_enabled = parse_bool_flag(getattr(old, "auto_clean", False), default=False)
    old_use_incremental = parse_bool_flag(getattr(old, "use_incremental", True), default=True)
    clean_enabled = _parse_schedule_bool_field(body, "clean_enabled", old_clean_enabled)
    if isinstance(clean_enabled, JSONResponse):
        return clean_enabled
    use_incremental = _parse_schedule_bool_field(body, "use_incremental", old_use_incremental)
    if isinstance(use_incremental, JSONResponse):
        return use_incremental

    # Map to real scheduler config
    # - schedule_type should be cron when enabled (UI only provides cron)
    new_config = ScheduleConfig(
        enabled=enabled,
        schedule_type="cron",
        cron_expression=scan_cron,
        interval_hours=int(getattr(old, "interval_hours", 24) or 24),
        scan_target=str(getattr(old, "scan_target", "all") or "all"),
        use_incremental=use_incremental,
        auto_clean=clean_enabled,
        clean_mode=str(getattr(old, "clean_mode", "trash") or "trash"),
        notify_on_complete=bool(getattr(old, "notify_on_complete", True)),
    )

    try:
        ok = await scheduler.update_config(new_config)
    except ConfigPersistenceError:
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.schedule.persist_failed", "定时任务配置未保存，请检查配置存储权限或磁盘状态"),
        )
    if not ok:
        return JSONResponse(status_code=400, content=_error_response("dedup.schedule.invalid_config", "cron 表达式无效"))

    return _success_response(
        {
            "enabled": new_config.enabled,
            "scan_cron": new_config.cron_expression or "0 3 * * *",
            "clean_enabled": new_config.auto_clean,
            "clean_cron": "",
            "use_incremental": new_config.use_incremental,
            "message": "定时任务配置已更新",
        }
    )


@router.get("/schedule/status", response_class=JSONResponse, response_model=GetScheduleStatusResponse)
async def get_schedule_status(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get schedule status."""
    log_fetch(logger, "获取定时任务状态")

    from services.dedup import get_scheduler

    scheduler = get_scheduler()
    try:
        status = await scheduler.get_status()
    except ScheduleConfigLoadError:
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.schedule.status_load_failed", "定时任务状态读取失败，请检查配置存储权限或文件内容"),
        )

    return _success_response(
        {
            "running": bool(getattr(status, "running", False)),
            "last_scan_time": getattr(status, "last_run_time", None),
            "last_clean_time": None,
            "next_scan_time": getattr(status, "next_run_time", None),
            "next_clean_time": None,
            "current_task_id": getattr(status, "last_run_task_id", None),
        }
    )


@router.post("/schedule/trigger", response_class=JSONResponse, response_model=TriggerScheduleResponse)
async def trigger_scheduled_task(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Manually trigger a scheduled task.

    The current scheduler supports trigger_now() which triggers a scan(+optional clean).
    We accept task_type for UI compatibility.
    """
    log_fetch(logger, "手动触发定时任务")

    read_body = getattr(request, "body", None)
    raw_body = await read_body() if callable(read_body) else None
    if raw_body == b"":
        body = {}
    else:
        body = await _json_object_or_error(request)
    task_type = str(body.get("task_type", "scan") or "scan")
    if task_type != "scan":
        return JSONResponse(status_code=400, content=_error_response("dedup.schedule.invalid_task_type", "当前仅支持触发 scan 任务"))

    from services.dedup import get_scheduler

    scheduler = get_scheduler()
    try:
        task_id = await scheduler.trigger_now()
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.schedule.trigger_failed", "定时任务触发失败，请检查调度器状态"))

    if task_id is None:
        return JSONResponse(status_code=409, content=_error_response("dedup.schedule.already_running", "当前已有定时任务运行中"))

    return _success_response({"task_type": task_type, "task_id": task_id, "message": f"已触发 {task_type} 任务"})
