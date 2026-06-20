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

from core.bool_flags import parse_bool_flag
from services.dedup.services.errors import OperationLogPersistenceError, WhitelistPersistenceError

from ._schemas import CleanResponse, ExportDuplicatesResponse
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["clean"])

_DRY_RUN_BOOL_TEXT = {"1", "true", "yes", "on", "0", "false", "no", "off"}
_VALID_CLEAN_ACTIONS = {"move", "trash", "delete"}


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


def _clean_whitelist_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content=_error_response("dedup.clean.whitelist_failed", "白名单读取失败，已停止清理以避免误删受保护文件"),
    )


def _clean_operation_log_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.clean.operation_log_failed", "清理操作已执行，但操作日志未保存，请检查操作日志存储状态"),
    )


def _clean_missing_action_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.missing_action", "缺少清理方式 action"))


def _clean_invalid_target_dir_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_target_dir", "target_dir 必须是目录 cid（整数）"))


def _clean_invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))


def _normalize_optional_task_id(task_id: Any) -> str | None:
    if not isinstance(task_id, str):
        return None
    normalized = task_id.strip()
    return normalized or None


def _validate_optional_task_id(body: Dict[str, Any]) -> JSONResponse | None:
    if "task_id" not in body:
        return None
    task_id = body.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        return _clean_invalid_task_id_response()
    return None


def _clean_no_scan_result_response() -> JSONResponse:
    return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))


def _clean_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.clean.load_failed", "扫描结果读取失败，请检查扫描结果存储状态"))


def _normalize_file_ids(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            return None
        file_id = item.strip()
        if not file_id:
            return None
        cleaned.append(file_id)
    return cleaned


def _parse_dry_run(value: Any) -> bool | None:
    if isinstance(value, str):
        text = value.strip().lower()
        if not text or text not in _DRY_RUN_BOOL_TEXT:
            return None
    return parse_bool_flag(value, default=False)


def _validate_clean_action(action: Any) -> JSONResponse | None:
    if action not in _VALID_CLEAN_ACTIONS:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_action", f"无效的清理方式: {action}"))
    return None


def _validate_target_dir(action: Any, target_dir: Any) -> JSONResponse | None:
    if target_dir is None:
        return None
    if not isinstance(target_dir, str) or not target_dir.strip():
        return _clean_invalid_target_dir_response()
    if action == "move":
        try:
            int(target_dir)
        except ValueError:
            return _clean_invalid_target_dir_response()
    return None


def _is_total_clean_failure(result: Any) -> bool:
    return result.failed_count > 0 and result.success_count == 0


def _is_all_skipped(result: Any) -> bool:
    """所有目标都被跳过, 没有失败也没有成功。"""
    return getattr(result, "skipped_count", 0) > 0 and result.success_count == 0 and result.failed_count == 0


async def _explicit_task_has_results(task_id: Any) -> bool:
    normalized_task_id = _normalize_optional_task_id(task_id)
    if normalized_task_id is None:
        return True
    from services.dedup.stores.task_store import get_task_store

    return await get_task_store().get_results(normalized_task_id) is not None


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
    file_ids = _normalize_file_ids(body.get("file_ids", []))
    if file_ids is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_file_ids", "file_ids 必须是非空字符串列表"))
    if "action" not in body:
        return _clean_missing_action_response()
    action = body.get("action")
    target_dir = body.get("target_dir")
    task_id = _normalize_optional_task_id(body.get("task_id"))
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))
    invalid_action_response = _validate_clean_action(action)
    if invalid_action_response is not None:
        return invalid_action_response
    invalid_target_dir_response = _validate_target_dir(action, target_dir)
    if invalid_target_dir_response is not None:
        return invalid_target_dir_response
    invalid_task_id_response = _validate_optional_task_id(body)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    if not await _explicit_task_has_results(task_id):
        return _clean_no_scan_result_response()
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    try:
        result = await cleaner.preview_clean(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir, task_id=task_id))
    except WhitelistPersistenceError:
        return _clean_whitelist_failed_response()
    return _success_response(_clean_result_payload(result, dry_run=True))


@router.post("/clean/execute", response_class=JSONResponse, response_model=CleanResponse)
async def clean_execute(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """Compatibility alias for the UI: execute clean operation."""
    body = await _json_object_or_error(request)
    body["dry_run"] = False
    file_ids = _normalize_file_ids(body.get("file_ids", []))
    if file_ids is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_file_ids", "file_ids 必须是非空字符串列表"))
    if "action" not in body:
        return _clean_missing_action_response()
    action = body.get("action")
    target_dir = body.get("target_dir")
    task_id = _normalize_optional_task_id(body.get("task_id"))
    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))
    invalid_action_response = _validate_clean_action(action)
    if invalid_action_response is not None:
        return invalid_action_response
    invalid_target_dir_response = _validate_target_dir(action, target_dir)
    if invalid_target_dir_response is not None:
        return invalid_target_dir_response
    invalid_task_id_response = _validate_optional_task_id(body)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    if not await _explicit_task_has_results(task_id):
        return _clean_no_scan_result_response()
    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    try:
        result = await cleaner.clean_files(CleanRequest(file_ids=file_ids, action=action, target_dir=target_dir, task_id=task_id))
    except WhitelistPersistenceError:
        return _clean_whitelist_failed_response()
    except OperationLogPersistenceError:
        return _clean_operation_log_failed_response()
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
    file_ids = _normalize_file_ids(body.get("file_ids", []))
    if file_ids is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_file_ids", "file_ids 必须是非空字符串列表"))
    if "action" not in body:
        return _clean_missing_action_response()
    action = body.get("action")
    target_dir = body.get("target_dir")
    dry_run = _parse_dry_run(body.get("dry_run", False))
    if dry_run is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_dry_run", "dry_run 必须是布尔值"))
    task_id = _normalize_optional_task_id(body.get("task_id"))

    if not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))

    invalid_action_response = _validate_clean_action(action)
    if invalid_action_response is not None:
        return invalid_action_response
    invalid_target_dir_response = _validate_target_dir(action, target_dir)
    if invalid_target_dir_response is not None:
        return invalid_target_dir_response
    invalid_task_id_response = _validate_optional_task_id(body)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    if not await _explicit_task_has_results(task_id):
        return _clean_no_scan_result_response()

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
        try:
            result = await cleaner.preview_clean(clean_request)
        except WhitelistPersistenceError:
            return _clean_whitelist_failed_response()
    else:
        try:
            result = await cleaner.clean_files(clean_request)
        except WhitelistPersistenceError:
            return _clean_whitelist_failed_response()
        except OperationLogPersistenceError:
            return _clean_operation_log_failed_response()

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
    if task_id is not None and not task_id.strip():
        return _clean_invalid_task_id_response()
    normalized_task_id = task_id.strip() if task_id is not None else None

    try:
        groups = await scanner.get_duplicate_groups(normalized_task_id)
    except Exception:
        return _clean_load_failed_response()
    if groups is None:
        return _clean_no_scan_result_response()

    export_payload = cleaner.export_duplicates(groups, include_recommended=include_recommended)
    try:
        return _success_response(json.loads(export_payload))
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        return JSONResponse(status_code=500, content=_error_response("dedup.clean.export_invalid_json", str(e)))
