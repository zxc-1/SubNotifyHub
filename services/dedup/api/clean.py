# -*- coding: utf-8 -*-
"""Clean operation API endpoints.

Endpoints:
- POST /clean - Execute clean operation on selected files
- POST /clean/preview - Preview clean operation (alias)
- POST /clean/execute - Execute clean operation (alias)
- GET /export - Export duplicate files list (JSON)
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["clean"])


def _clean_result_payload(result: Any, *, dry_run: bool) -> Dict[str, Any]:
    return {
        "success_count": result.success_count,
        "failed_count": result.failed_count,
        "released_size": result.released_size,
        "failed_files": result.failed_files,
        "dry_run": dry_run,
    }


def _clean_failed_response(result: Any) -> JSONResponse:
    message = f"{result.failed_count} 个文件清理失败，未清理任何文件"
    return JSONResponse(status_code=400, content=_error_response("CLEAN_FAILED", message))


def _is_total_clean_failure(result: Any) -> bool:
    return result.failed_count > 0 and result.success_count == 0


# ---------------------------------------------------------------------------
# Compatibility aliases
# ---------------------------------------------------------------------------


@router.post("/clean/preview", response_class=JSONResponse)
async def clean_preview(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Compatibility alias for the UI: preview clean operation."""
    body = await request.json()
    body["dry_run"] = True
    # Reuse the main handler by synthesizing a new request-like object.
    # FastAPI Request is immutable, so just inline the core logic here.
    file_ids = body.get("file_ids", [])
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("NO_FILES", "未指定要清理的文件"))
    if action not in ("move", "trash", "delete"):
        return JSONResponse(status_code=400, content=_error_response("INVALID_ACTION", f"无效的清理方式: {action}"))
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    result = await cleaner.preview_clean(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir))
    return _success_response(_clean_result_payload(result, dry_run=True))


@router.post("/clean/execute", response_class=JSONResponse)
async def clean_execute(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Compatibility alias for the UI: execute clean operation."""
    body = await request.json()
    body["dry_run"] = False
    file_ids = body.get("file_ids", [])
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("NO_FILES", "未指定要清理的文件"))
    if action not in ("move", "trash", "delete"):
        return JSONResponse(status_code=400, content=_error_response("INVALID_ACTION", f"无效的清理方式: {action}"))
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    result = await cleaner.clean_files(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir))
    if _is_total_clean_failure(result):
        return _clean_failed_response(result)

    return _success_response(_clean_result_payload(result, dry_run=False))


@router.post("/clean", response_class=JSONResponse)
async def clean_files(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Execute clean operation on selected files."""
    log_fetch(logger, "执行清理操作")

    try:
        body = await request.json()
        file_ids = body.get("file_ids", [])
        action = body.get("action", "move")
        target_dir = body.get("target_dir")
        dry_run = body.get("dry_run", False)

        if not file_ids:
            return JSONResponse(status_code=400, content=_error_response("NO_FILES", "未指定要清理的文件"))

        if action not in ("move", "trash", "delete"):
            return JSONResponse(status_code=400, content=_error_response("INVALID_ACTION", f"无效的清理方式: {action}"))

        from services.dedup import CleanRequest, get_cleaner

        cleaner = get_cleaner()
        clean_request = CleanRequest(
            file_ids=file_ids,
            action=action,
            target_dir=target_dir,
        )

        if dry_run:
            # Preview mode - just return what would be cleaned
            result = await cleaner.preview_clean(clean_request)
        else:
            result = await cleaner.clean_files(clean_request)

        if not dry_run and _is_total_clean_failure(result):
            return _clean_failed_response(result)

        return _success_response(_clean_result_payload(result, dry_run=dry_run))

    except Exception as e:
        logger.fail(f"执行清理操作失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("CLEAN_FAILED", str(e)))


@router.get("/export", response_class=JSONResponse)
async def export_duplicates(
    request: Request,
    task_id: Optional[str] = Query(None, description="Task ID"),
    format: str = Query("json", description="Export format: json or csv"),
    include_recommended: bool = Query(False, description="Whether to include recommended files"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Export duplicate files list."""
    log_fetch(logger, f"导出重复文件列表 - format={format}")

    try:
        from services.dedup import get_cleaner, get_media_scanner

        cleaner = get_cleaner()
        scanner = get_media_scanner()

        if format != "json":
            return JSONResponse(status_code=400, content=_error_response("UNSUPPORTED_FORMAT", f"暂不支持 {format} 格式导出"))

        groups = await scanner.get_duplicate_groups(task_id)
        if groups is None:
            return JSONResponse(status_code=404, content=_error_response("NO_SCAN_RESULT", "没有扫描结果"))

        export_payload = cleaner.export_duplicates(groups, include_recommended=include_recommended)
        try:
            return _success_response(json.loads(export_payload))
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            return JSONResponse(status_code=500, content=_error_response("EXPORT_INVALID_JSON", str(e)))

    except Exception as e:
        logger.fail(f"导出重复文件列表失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("EXPORT_FAILED", str(e)))
