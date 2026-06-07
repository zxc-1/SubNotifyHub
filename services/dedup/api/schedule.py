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

from services.dedup.services.errors import ConfigPersistenceError

from ._schemas import (
    GetScheduleConfigResponse,
    GetScheduleStatusResponse,
    TriggerScheduleResponse,
    UpdateScheduleConfigResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["schedule"])


def _coalesce_str(*values: Optional[str], default: str = "") -> str:
    for v in values:
        if isinstance(v, str) and v.strip() != "":
            return v
    return default


@router.get("/schedule/config", response_class=JSONResponse, response_model=GetScheduleConfigResponse)
async def get_schedule_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get schedule configuration."""
    log_fetch(logger, "获取定时任务配置")

    from services.dedup import get_scheduler

    scheduler = get_scheduler()
    config = await scheduler.get_config()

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
    old = await scheduler.get_config()

    enabled = bool(body.get("enabled", False))
    scan_cron = _coalesce_str(body.get("scan_cron"), getattr(old, "cron_expression", None), default="0 3 * * *")
    clean_enabled = bool(body.get("clean_enabled", getattr(old, "auto_clean", False)))
    use_incremental = bool(body.get("use_incremental", getattr(old, "use_incremental", True)))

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
    status = await scheduler.get_status()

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

    body = await _json_object_or_error(request)
    task_type = str(body.get("task_type", "scan") or "scan")

    from services.dedup import get_scheduler

    scheduler = get_scheduler()
    task_id = await scheduler.trigger_now()

    if task_id is None:
        return JSONResponse(status_code=409, content=_error_response("dedup.schedule.already_running", "当前已有定时任务运行中"))

    return _success_response({"task_type": task_type, "task_id": task_id, "message": f"已触发 {task_type} 任务"})
