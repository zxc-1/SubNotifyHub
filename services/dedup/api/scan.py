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
from importlib import import_module
from typing import Any, AsyncGenerator, Dict, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ._schemas import (
    CancelScanResponse,
    GetScanActiveResponse,
    GetScanStatusResponse,
    PauseScanResponse,
    ResumeScanResponse,
    StartScanResponse,
)
from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

try:
    from sse_starlette.sse import EventSourceResponse  # type: ignore
except Exception:  # optional dependency in some runtimes/tests
    EventSourceResponse = None  # type: ignore


router = APIRouter(tags=["scan"])


def _sse_event(event: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Build an SSE event whose data is valid JSON for browser EventSource."""
    return {"event": event, "data": json.dumps(data, ensure_ascii=False)}


class ScanStartRequest(BaseModel):
    """Body schema for ``POST /scan/start``.

    历史上这个端点把业务参数全放在 query string 里, 改成 body POST 是为了:
    - 长 path_filter / emby_library 不再受 URL 长度限制
    - 后续扩展字段不必再争夺 query 参数命名空间
    """

    target: str = Field("all", description="Scan target: 115, emby, or all")
    video_only: bool = Field(True, description="Only scan video files")
    recursive: bool = Field(True, description="Recursive scan")
    path_filter: Optional[str] = Field(None, description="Path filter")
    scope_cid: Optional[int] = Field(None, description="(115) Restrict scan to a directory cid")
    emby_library: Optional[str] = Field(None, description="(Emby) Restrict scan to a library name")


def _bootstrap_module() -> Any:
    return import_module("services.dedup.bootstrap")


def _scan_options_class() -> Any:
    return import_module("services.dedup.models.scan").ScanOptions


def _get_media_scanner() -> Any:
    return import_module("services.dedup.services.scanner").get_media_scanner()


def _scan_status_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.scan.status_load_failed", "扫描任务状态读取失败，请检查任务存储状态"))


def _scan_control_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.scan.control_failed", "扫描任务控制失败，请检查任务存储或运行状态"))


def _scan_invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))


def _scan_invalid_target_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.scan.invalid_target", "target 必须是 115、emby 或 all"))


def _normalize_scan_target(target: str) -> str | None:
    normalized = str(target or "").strip().lower()
    if normalized not in {"115", "emby", "all"}:
        return None
    return normalized


def _normalize_task_id(task_id: str) -> str | None:
    normalized = task_id.strip()
    return normalized or None


@router.post("/scan/start", response_class=JSONResponse, response_model=StartScanResponse)
async def start_scan(
    request: Request,
    body: ScanStartRequest,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Start a new scan task.

    Returns task_id for tracking progress.
    """
    target = _normalize_scan_target(body.target)
    if target is None:
        return _scan_invalid_target_response()
    video_only = body.video_only
    recursive = body.recursive
    path_filter = body.path_filter
    scope_cid = body.scope_cid
    emby_library = body.emby_library
    log_fetch(logger, f"启动扫描任务 - 目标={target}")

    # 检查 115 客户端是否可用（如果扫描目标包含 115）
    if target in ("115", "all"):
        client = _bootstrap_module().get_cloud115_client()
        if client is None:
            return JSONResponse(
                status_code=400,
                content=_error_response(
                    "dedup.scan.cloud115_not_configured",
                    "未配置 CLOUD115_COOKIE，请先在设置中配置 115 Cookie 或通过 /115login 扫码登录",
                ),
            )

    scanner = _get_media_scanner()
    options = _scan_options_class()(
        target=target,
        video_only=video_only,
        recursive=recursive,
        path_filter=path_filter,
        scope_cid=scope_cid,
        emby_library=emby_library,
    )

    task_id = await scanner.start_scan(options)

    return _success_response(
        {
            "task_id": task_id,
            "status": "pending",
            "message": "扫描任务已创建",
        }
    )


@router.get("/scan/active", response_class=JSONResponse, response_model=GetScanActiveResponse)
async def get_active_scan(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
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
        logger.warn_once(
            "⚠️ 获取活动任务失败：已返回稳定错误响应。建议：请稍后刷新页面重试；如持续出现请检查任务存储。详情：%s",
            e,
            exc=e,
        )
        return JSONResponse(status_code=500, content=_error_response("dedup.scan.active_load_failed", "活动扫描任务读取失败，请检查任务存储状态"))


@router.get("/scan/{task_id}", response_class=JSONResponse, response_model=GetScanStatusResponse)
async def get_scan_status(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get scan task status."""
    log_fetch(logger, f"获取扫描任务状态 - task_id={task_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _scan_invalid_task_id_response()

    scanner = _get_media_scanner()
    try:
        status = await scanner.get_task_status(normalized_task_id)
    except Exception:
        return _scan_status_load_failed_response()

    if status is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.scan.task_not_found", f"任务 {normalized_task_id} 不存在"))

    return _success_response(
        {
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
        }
    )


@router.post("/scan/{task_id}/cancel", response_class=JSONResponse, response_model=CancelScanResponse)
async def cancel_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Cancel a running scan task."""
    log_fetch(logger, f"取消扫描任务 - task_id={task_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _scan_invalid_task_id_response()

    scanner = _get_media_scanner()
    try:
        success = await scanner.cancel_task(normalized_task_id)
    except Exception:
        return _scan_control_failed_response()

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.scan.task_not_found", f"任务 {normalized_task_id} 不存在或无法取消"))

    return _success_response(
        {
            "task_id": normalized_task_id,
            "cancelled": True,
            "message": "任务已取消",
        }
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
        normalized_task_id = _normalize_task_id(task_id)
        if normalized_task_id is None:
            yield _sse_event(
                "scan_error",
                {"code": "dedup.clean.invalid_task_id", "message": "task_id 必须是非空字符串", "task_id": task_id},
            )
            return

        scanner = _get_media_scanner()
        last_progress = -1.0

        while True:
            # Check if client disconnected
            if await request.is_disconnected():
                break

            try:
                status = await scanner.get_task_status(normalized_task_id)
            except Exception:
                yield _sse_event(
                    "scan_error",
                    {"code": "dedup.scan.status_load_failed", "message": "扫描任务状态读取失败，请检查任务存储状态", "task_id": normalized_task_id},
                )
                break

            if status is None:
                yield _sse_event(
                    "scan_error",
                    {"code": "dedup.scan.task_not_found", "message": f"任务 {normalized_task_id} 不存在", "task_id": normalized_task_id},
                )
                break

            # Only send update if progress changed
            if status.progress != last_progress:
                last_progress = status.progress
                yield _sse_event(
                    "progress",
                    {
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
                )

            # Check if task completed
            if status.status in ("completed", "failed", "cancelled"):
                yield _sse_event(
                    "complete",
                    {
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
                    },
                )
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
                payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
                yield f"data: {payload}\n\n".encode("utf-8")
            else:
                yield b"\n"

    return StreamingResponse(_sse_bytes(), media_type="text/event-stream")


@router.post("/scan/{task_id}/pause", response_class=JSONResponse, response_model=PauseScanResponse)
async def pause_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Pause a running scan task."""
    log_fetch(logger, f"暂停扫描任务 - task_id={task_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _scan_invalid_task_id_response()

    scanner = _get_media_scanner()
    try:
        success = await scanner.pause_task(normalized_task_id)
    except Exception:
        return _scan_control_failed_response()

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.scan.task_not_found", f"任务 {normalized_task_id} 不存在或无法暂停"))

    return _success_response(
        {
            "task_id": normalized_task_id,
            "paused": True,
            "message": "任务已暂停",
        }
    )


@router.post("/scan/{task_id}/resume", response_class=JSONResponse, response_model=ResumeScanResponse)
async def resume_scan(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Resume a paused scan task."""
    log_fetch(logger, f"恢复扫描任务 - task_id={task_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _scan_invalid_task_id_response()

    scanner = _get_media_scanner()
    try:
        success = await scanner.resume_task(normalized_task_id)
    except Exception:
        return _scan_control_failed_response()

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.scan.task_not_found", f"任务 {normalized_task_id} 不存在或无法恢复"))

    return _success_response(
        {
            "task_id": normalized_task_id,
            "resumed": True,
            "message": "任务已恢复",
        }
    )
