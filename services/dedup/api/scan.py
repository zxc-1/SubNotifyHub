# -*- coding: utf-8 -*-
"""Scan task API endpoints.

Endpoints:
- POST /scan/start - Start a new scan task
- GET /scan/{task_id} - Get scan task status
- POST /scan/{task_id}/cancel - Cancel a running scan task
- GET /scan/{task_id}/sse - SSE endpoint for real-time progress
- POST /scan/{task_id}/pause - Pause a running scan task
- POST /scan/{task_id}/resume - Resume a paused scan task
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Optional, AsyncGenerator

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse
try:
    from sse_starlette.sse import EventSourceResponse  # type: ignore
except Exception:  # optional dependency in some runtimes/tests
    EventSourceResponse = None  # type: ignore

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["scan"])


@router.post("/scan/start", response_class=JSONResponse)
async def start_scan(
    request: Request,
    target: str = Query("all", description="Scan target: 115, emby, or all"),
    video_only: bool = Query(True, description="Only scan video files"),
    recursive: bool = Query(True, description="Recursive scan"),
    path_filter: Optional[str] = Query(None, description="Path filter"),
    scope_cid: Optional[int] = Query(None, description="(115) Restrict scan to a directory cid"),
    emby_library: Optional[str] = Query(None, description="(Emby) Restrict scan to a library name"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Start a new scan task.
    
    Returns task_id for tracking progress.
    """
    log_fetch(logger, f"启动扫描任务 - 目标={target}")
    
    try:
        from services.dedup import get_media_scanner, ScanOptions
        from services.dedup.factory import get_cloud115_client
        
        # 检查 115 客户端是否可用（如果扫描目标包含 115）
        if target in ("115", "all"):
            client = get_cloud115_client()
            if client is None:
                return JSONResponse(
                    status_code=400,
                    content=_error_response(
                        "CLOUD115_NOT_CONFIGURED",
                        "未配置 CLOUD115_COOKIE，请先在设置中配置 115 Cookie 或通过 /115login 扫码登录"
                    )
                )
        
        scanner = get_media_scanner()
        options = ScanOptions(
            target=target,
            video_only=video_only,
            recursive=recursive,
            path_filter=path_filter,
            scope_cid=scope_cid,
            emby_library=emby_library,
        )
        
        task_id = await scanner.start_scan(options)
        
        return _success_response({
            "task_id": task_id,
            "status": "pending",
            "message": "扫描任务已创建",
        })
        
    except Exception as e:
        logger.fail(f"启动扫描任务失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("SCAN_START_FAILED", str(e))
        )


@router.get("/scan/active", response_class=JSONResponse)
async def get_active_scan(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get the latest active scan task, if any.

    Used by frontend to restore scan progress after page reload.
    """
    log_fetch(logger, "获取当前活动扫描任务")
    try:
        from services.dedup.stores.task_store import get_task_store

        task_store = get_task_store()
        task = await task_store.get_latest_active_task()
        if not task:
            return _success_response({"has_active": False})
        d = task.to_dict() if hasattr(task, "to_dict") else task.__dict__
        d["has_active"] = True
        return _success_response(d)
    except Exception as e:
        logger.detail("获取活动任务失败: %s", e, exc_info=True)
        return _success_response({"has_active": False})


@router.get("/scan/{task_id}", response_class=JSONResponse)
async def get_scan_status(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get scan task status."""
    log_fetch(logger, f"获取扫描任务状态 - task_id={task_id}")
    
    try:
        from services.dedup import get_media_scanner
        
        scanner = get_media_scanner()
        status = await scanner.get_task_status(task_id)
        
        if status is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("TASK_NOT_FOUND", f"任务 {task_id} 不存在")
            )
        
        return _success_response({
            "task_id": status.task_id,
            "status": status.status,
            "progress": status.progress,
            "scanned_count": status.scanned_count,
            "total_count": status.total_count,
            "current_path": status.current_path,
            "duplicate_groups": status.duplicate_groups,
            "duplicate_files": status.duplicate_files,
            "reclaimable_size": status.reclaimable_size,
            "error_message": status.error_message,
            "started_at": status.started_at,
            "completed_at": status.completed_at,
        })
        
    except Exception as e:
        logger.fail(f"获取扫描任务状态失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_STATUS_FAILED", str(e))
        )


@router.post("/scan/{task_id}/cancel", response_class=JSONResponse)
async def cancel_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Cancel a running scan task."""
    log_fetch(logger, f"取消扫描任务 - task_id={task_id}")
    
    try:
        from services.dedup import get_media_scanner
        
        scanner = get_media_scanner()
        success = await scanner.cancel_task(task_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("TASK_NOT_FOUND", f"任务 {task_id} 不存在或无法取消")
            )
        
        return _success_response({
            "task_id": task_id,
            "cancelled": True,
            "message": "任务已取消",
        })
        
    except Exception as e:
        logger.fail(f"取消扫描任务失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("CANCEL_FAILED", str(e))
        )


@router.get("/scan/{task_id}/sse")
async def scan_progress_sse(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Any:
    """SSE endpoint for real-time scan progress updates."""
    log_fetch(logger, f"SSE 进度推送 - task_id={task_id}")
    
    async def event_generator() -> AsyncGenerator[Dict[str, Any], None]:
        from services.dedup import get_media_scanner
        
        scanner = get_media_scanner()
        last_progress = -1.0
        
        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                break
            
            status = await scanner.get_task_status(task_id)
            
            if status is None:
                yield {
                    "event": "error",
                    "data": {"code": "TASK_NOT_FOUND", "message": f"任务 {task_id} 不存在"},
                }
                break
            
            # Only send update if progress changed
            if status.progress != last_progress:
                last_progress = status.progress
                yield {
                    "event": "progress",
                    "data": {
                        "task_id": status.task_id,
                        "status": status.status,
                        "progress": status.progress,
                        "scanned_count": status.scanned_count,
                        "total_count": status.total_count,
                        "current_path": status.current_path,
                        "duplicate_groups": status.duplicate_groups,
                        "duplicate_files": status.duplicate_files,
                        "reclaimable_size": status.reclaimable_size,
                    },
                }
            
            # Check if task completed
            if status.status in ("completed", "failed", "cancelled"):
                yield {
                    "event": "complete",
                    "data": {
                        "task_id": status.task_id,
                        "status": status.status,
                        "duplicate_groups": status.duplicate_groups,
                        "duplicate_files": status.duplicate_files,
                        "reclaimable_size": status.reclaimable_size,
                        "error_message": status.error_message,
                    },
                }
                break
            
            await asyncio.sleep(0.5)  # Poll every 500ms
    
    if EventSourceResponse is not None:
        return EventSourceResponse(event_generator())

    # Fallback: minimal SSE stream without sse-starlette (keeps app importable).
    from fastapi.responses import StreamingResponse

    async def _sse_bytes() -> AsyncGenerator[bytes, None]:
        async for ev in event_generator():
            event = ev.get("event")
            data = ev.get("data")
            if event:
                yield f"event: {event}\n".encode("utf-8")
            if data is not None:
                yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
            else:
                yield b"\n"

    return StreamingResponse(_sse_bytes(), media_type="text/event-stream")


@router.post("/scan/{task_id}/pause", response_class=JSONResponse)
async def pause_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Pause a running scan task."""
    log_fetch(logger, f"暂停扫描任务 - task_id={task_id}")
    
    try:
        from services.dedup import get_media_scanner
        
        scanner = get_media_scanner()
        success = await scanner.pause_task(task_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("TASK_NOT_FOUND", f"任务 {task_id} 不存在或无法暂停")
            )
        
        return _success_response({
            "task_id": task_id,
            "paused": True,
            "message": "任务已暂停",
        })
        
    except Exception as e:
        logger.fail(f"暂停扫描任务失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("PAUSE_FAILED", str(e))
        )


@router.post("/scan/{task_id}/resume", response_class=JSONResponse)
async def resume_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Resume a paused scan task."""
    log_fetch(logger, f"恢复扫描任务 - task_id={task_id}")
    
    try:
        from services.dedup import get_media_scanner
        
        scanner = get_media_scanner()
        success = await scanner.resume_task(task_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("TASK_NOT_FOUND", f"任务 {task_id} 不存在或无法恢复")
            )
        
        return _success_response({
            "task_id": task_id,
            "resumed": True,
            "message": "任务已恢复",
        })
        
    except Exception as e:
        logger.fail(f"恢复扫描任务失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("RESUME_FAILED", str(e))
        )