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

from ._schemas import CleanResponse, ExportDuplicatesResponse
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["clean"])


def _clean_result_payload(result: Any, *, dry_run: bool) -> Dict[str, Any]:
    return {
        "success_count": result.success_count,
        "failed_count": result.failed_count,
        "skipped_count": getattr(result, "skipped_count", 0),
        "released_size": result.released_size,
        "failed_files": result.failed_files,
        "dry_run": dry_run,
    }


def _clean_failed_response(result: Any) -> JSONResponse:
    message = f"{result.failed_count} 个文件清理失败，未清理任何文件"
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.failed", message))


def _clean_all_skipped_response(result: Any) -> JSONResponse:
    """所有目标都被跳过 (典型场景: 全部命中白名单), 没有任何文件被清理。

    与 ALL_FAILED 不同, ALL_SKIPPED 不是"清理失败", 而是"清理操作被业务规则拒绝",
    UI 应当提示"白名单保护"而不是"清理失败"。
    """
    skipped = getattr(result, "skipped_count", 0)
    message = f"{skipped} 个文件被跳过 (例如白名单保护), 未清理任何文件"
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.all_skipped", message))


def _is_total_clean_failure(result: Any) -> bool:
    return result.failed_count > 0 and result.success_count == 0


def _is_all_skipped(result: Any) -> bool:
    """所有目标都被跳过, 没有失败也没有成功。"""
    return getattr(result, "skipped_count", 0) > 0 and result.success_count == 0 and result.failed_count == 0


# ---------------------------------------------------------------------------
# Compatibility aliases
# ---------------------------------------------------------------------------


@router.post("/clean/preview", response_class=JSONResponse, response_model=CleanResponse)
async def clean_preview(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """Compatibility alias for the UI: preview clean operation."""
    body = await _json_object_or_error(request)
    body["dry_run"] = True
    # Reuse the main handler by synthesizing a new request-like object.
    # FastAPI Request is immutable, so just inline the core logic here.
    file_ids = body.get("file_ids", [])
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    task_id = body.get("task_id")
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))
    if action not in ("move", "trash", "delete"):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_action", f"无效的清理方式: {action}"))
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    result = await cleaner.preview_clean(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir, task_id=task_id))
    return _success_response(_clean_result_payload(result, dry_run=True))


@router.post("/clean/execute", response_class=JSONResponse, response_model=CleanResponse)
async def clean_execute(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """Compatibility alias for the UI: execute clean operation."""
    body = await _json_object_or_error(request)
    body["dry_run"] = False
    file_ids = body.get("file_ids", [])
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    task_id = body.get("task_id")
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))
    if action not in ("move", "trash", "delete"):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_action", f"无效的清理方式: {action}"))
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    result = await cleaner.clean_files(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir, task_id=task_id))
    if _is_all_skipped(result):
        return _clean_all_skipped_response(result)
    if _is_total_clean_failure(result):
        return _clean_failed_response(result)

    return _success_response(_clean_result_payload(result, dry_run=False))


@router.post("/clean", response_class=JSONResponse, response_model=CleanResponse)
async def clean_files(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Execute clean operation on selected files."""
    log_fetch(logger, "执行清理操作")

    body = await _json_object_or_error(request)
    file_ids = body.get("file_ids", [])
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    dry_run = body.get("dry_run", False)
    task_id = body.get("task_id")

    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))

    if action not in ("move", "trash", "delete"):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_action", f"无效的清理方式: {action}"))

    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    clean_request = CleanRequest(
        file_ids=file_ids,
        action=action,
        target_dir=target_dir,
        task_id=task_id,
    )

    if dry_run:
        # Preview mode - just return what would be cleaned
        result = await cleaner.preview_clean(clean_request)
    else:
        result = await cleaner.clean_files(clean_request)

    if not dry_run:
        if _is_all_skipped(result):
            return _clean_all_skipped_response(result)
        if _is_total_clean_failure(result):
            return _clean_failed_response(result)

    return _success_response(_clean_result_payload(result, dry_run=dry_run))


@router.get("/export", response_class=JSONResponse, response_model=ExportDuplicatesResponse)
async def export_duplicates(
    request: Request,
    task_id: Optional[str] = Query(None, description="Task ID"),
    format: str = Query("json", description="Export format: json or csv"),
    include_recommended: bool = Query(False, description="Whether to include recommended files"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Export duplicate files list."""
    log_fetch(logger, f"导出重复文件列表 - format={format}")

    from services.dedup import get_cleaner, get_media_scanner

    cleaner = get_cleaner()
    scanner = get_media_scanner()

    if format != "json":
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.unsupported_format", f"暂不支持 {format} 格式导出"))

    groups = await scanner.get_duplicate_groups(task_id)
    if groups is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))

    export_payload = cleaner.export_duplicates(groups, include_recommended=include_recommended)
    try:
        return _success_response(json.loads(export_payload))
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        return JSONResponse(status_code=500, content=_error_response("dedup.clean.export_invalid_json", str(e)))
