# -*- coding: utf-8 -*-
"""Schedule API endpoints (Admin UI).

Notes
-----
The underlying scheduler implementation is :
    services.dedup.services.scheduler.DedupScheduler

That scheduler currently supports a single schedule (cron or interval) which
can run scan, and optionally auto-clean after scan.

However, the admin UI (static/js/dedup.js) expects a slightly different schema
("scan_cron" + "clean_cron"). To keep the UI stable, this API layer maps the
UI schema to the actual scheduler fields:

- scan_cron  -> ScheduleConfig.cron_expression
- clean_enabled -> ScheduleConfig.auto_clean
- clean_cron is accepted/returned for compatibility, but the current scheduler
  does not support an independent clean-only cron. (We keep it as a no-op.)

Also, the scheduler's get_config/get_status/update_config are synchronous.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["schedule"])


def _coalesce_str(*values: Optional[str], default: str = "") -> str:
    for v in values:
        if isinstance(v, str) and v.strip() != "":
            return v
    return default


@router.get("/schedule/config", response_class=JSONResponse)
async def get_schedule_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get schedule configuration."""
    log_fetch(logger, "获取定时任务配置")

    try:
        from services.dedup import get_scheduler

        scheduler = get_scheduler()
        config = scheduler.get_config()  # sync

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

    except Exception as e:
        logger.fail(f"获取定时任务配置失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("GET_SCHEDULE_CONFIG_FAILED", str(e)))


@router.put("/schedule/config", response_class=JSONResponse)
async def update_schedule_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Update schedule configuration."""
    log_fetch(logger, "更新定时任务配置")

    try:
        body = await request.json()

        from services.dedup import ScheduleConfig, get_scheduler

        scheduler = get_scheduler()
        old = scheduler.get_config()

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

        ok = scheduler.update_config(new_config)  # sync
        if not ok:
            return JSONResponse(status_code=400, content=_error_response("INVALID_SCHEDULE_CONFIG", "cron 表达式无效"))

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

    except Exception as e:
        logger.fail(f"更新定时任务配置失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("UPDATE_SCHEDULE_CONFIG_FAILED", str(e)))


@router.get("/schedule/status", response_class=JSONResponse)
async def get_schedule_status(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get schedule status."""
    log_fetch(logger, "获取定时任务状态")

    try:
        from services.dedup import get_scheduler

        scheduler = get_scheduler()
        status = scheduler.get_status()  # sync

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

    except Exception as e:
        logger.fail(f"获取定时任务状态失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("GET_SCHEDULE_STATUS_FAILED", str(e)))


@router.post("/schedule/trigger", response_class=JSONResponse)
async def trigger_scheduled_task(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Manually trigger a scheduled task.

    The current scheduler supports trigger_now() which triggers a scan(+optional clean).
    We accept task_type for UI compatibility.
    """
    log_fetch(logger, "手动触发定时任务")

    try:
        body = await request.json()
        task_type = str(body.get("task_type", "scan") or "scan")

        from services.dedup import get_scheduler

        scheduler = get_scheduler()
        task_id = await scheduler.trigger_now()

        if task_id is None:
            return JSONResponse(status_code=409, content=_error_response("SCHEDULE_ALREADY_RUNNING", "当前已有定时任务运行中"))

        return _success_response({"task_type": task_type, "task_id": task_id, "message": f"已触发 {task_type} 任务"})

    except Exception as e:
        logger.fail(f"手动触发定时任务失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("TRIGGER_FAILED", str(e)))
