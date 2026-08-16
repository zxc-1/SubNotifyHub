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

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from services.dedup.models.clean_plan import CleanRequest as CleanPlanRequest
from services.dedup.services.clean_plan_service import CleanPlanValidationError, get_clean_plan_service
from services.dedup.services.errors import OperationLogPersistenceError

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


def _file_ids_or_error(value: Any) -> list[str] | JSONResponse:
    if not isinstance(value, list):
        return JSONResponse(
            status_code=400,
            content=_error_response("dedup.clean.invalid_file_ids", "file_ids 必须是非空数组"),
        )
    if not value:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_files", "未指定要清理的文件"))
    file_ids = [str(item).strip() for item in value if isinstance(item, str) and str(item).strip()]
    if len(file_ids) != len(value):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_file_ids", "file_ids 必须是非空字符串数组"))
    return file_ids


def _parse_dry_run_or_error(value: Any) -> bool | JSONResponse:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if not text:
            return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_dry_run", "dry_run 必须是布尔值"))
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_dry_run", "dry_run 必须是布尔值"))
    return parse_bool_flag(value, default=False)


async def _clean_json_object_or_response(request: Request) -> dict[str, Any] | JSONResponse:
    try:
        return await _json_object_or_error(request)
    except HTTPException as exc:
        if exc.status_code == 400 and exc.detail in {"INVALID_JSON", "JSON_OBJECT_REQUIRED"}:
            return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_json", "请求体必须是 JSON object"))
        raise


def _action_or_error(body: dict[str, Any]) -> str | JSONResponse:
    if "action" not in body:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.missing_action", "必须显式指定清理方式"))
    action = str(body.get("action") or "").strip()
    if action not in ("move", "trash"):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_action", f"无效的清理方式: {action}"))
    return action


def _target_dir_or_error(action: str, value: Any) -> str | None | JSONResponse:
    if value is None:
        return None
    if action != "move":
        return str(value).strip()
    if not isinstance(value, (str, int)):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_target_dir", "移动目标目录必须是有效目录 ID"))
    target_dir = str(value).strip()
    if not target_dir or not target_dir.isdigit():
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_target_dir", "移动目标目录必须是有效目录 ID"))
    return target_dir


def _local_action_or_error(body: dict[str, Any]) -> str | JSONResponse:
    raw = body.get("local_action", "none")
    local_action = str(raw or "none").strip() or "none"
    if local_action not in {"none", "quarantine"}:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_local_action", "无效的本地清理方式"))
    return local_action


def _clean_plan_request(file_ids: list[str], action: str, target_dir: str | None, local_action: str, task_id: str | None) -> CleanPlanRequest:
    return CleanPlanRequest(
        file_ids=tuple(file_ids),
        action=action,
        target_dir=target_dir,
        local_action=local_action,
        task_id=task_id,
    )


def _clean_plan_validation_response(exc: CleanPlanValidationError) -> JSONResponse:
    code_map = {
        "FILE_IDS_REQUIRED": ("dedup.clean.no_files", "未指定要清理的文件"),
        "DUPLICATE_FILE_IDS": ("dedup.clean.invalid_file_ids", "file_ids 不能重复"),
        "PERMANENT_DELETE_UNSUPPORTED": ("dedup.clean.invalid_action", "不支持永久删除"),
        "LOCAL_ACTION_INVALID": ("dedup.clean.invalid_local_action", "无效的本地清理方式"),
        "TARGET_CID_REQUIRED": ("dedup.clean.invalid_target_dir", "移动目标目录必须是有效目录 ID"),
    }
    code, message = code_map.get(exc.code, ("dedup.clean.invalid_plan", "清理计划请求无效"))
    return JSONResponse(status_code=400, content=_error_response(code, message))


def _task_id_or_error(body: dict[str, Any]) -> str | None | JSONResponse:
    if "task_id" not in body or body.get("task_id") is None:
        return None
    value = body.get("task_id")
    if not isinstance(value, str):
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))
    task_id = value.strip()
    if not task_id:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))
    return task_id


def _plan_id_or_error(body: dict[str, Any]) -> str | JSONResponse:
    value = body.get("plan_id")
    if not isinstance(value, str) or not value.strip():
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.plan_required", "必须提供 plan_id"))
    return value.strip()


async def _ensure_explicit_task_results(task_id: str | None) -> JSONResponse | None:
    if task_id is None:
        return None
    from services.dedup.stores.task_store import get_task_store

    results = await get_task_store().get_results(task_id)
    if not results:
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))
    return None


def _clean_error_response(exc: Exception) -> JSONResponse | None:
    if isinstance(exc, OperationLogPersistenceError):
        return JSONResponse(status_code=500, content=_error_response("dedup.clean.operation_log_failed", "操作日志未保存，清理结果未提交"))
    return None


def _clean_failed_response(result: Any) -> JSONResponse:
    message = f"{result.failed_count} 个文件清理失败，未清理任何文件"
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.failed", message))


def _clean_all_skipped_response(result: Any) -> JSONResponse:
    """所有目标都被跳过 (例如文件信息缺失), 没有任何文件被清理。

    与 ALL_FAILED 不同, ALL_SKIPPED 不是"清理失败", 而是"没有可清理的目标",
    UI 应当提示"未清理任何文件"而不是"清理失败"。
    """
    skipped = getattr(result, "skipped_count", 0)
    message = f"{skipped} 个文件被跳过, 未清理任何文件"
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.all_skipped", message))


def _is_total_clean_failure(result: Any) -> bool:
    return result.failed_count > 0 and result.success_count == 0


def _is_all_skipped(result: Any) -> bool:
    """所有目标都被跳过, 没有失败也没有成功。"""
    return getattr(result, "skipped_count", 0) > 0 and result.success_count == 0 and result.failed_count == 0


def _clean_response_from_result(result: Any, *, dry_run: bool) -> Dict[str, Any] | JSONResponse:
    if dry_run:
        return _success_response(_clean_result_payload(result, dry_run=dry_run))
    if _is_all_skipped(result):
        return _clean_all_skipped_response(result)
    if _is_total_clean_failure(result):
        return _clean_failed_response(result)
    return _success_response(_clean_result_payload(result, dry_run=dry_run))


# ---------------------------------------------------------------------------
# Compatibility aliases
# ---------------------------------------------------------------------------


@router.post("/clean/preview", response_class=JSONResponse, response_model=None)
async def clean_preview(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """Preview clean operation by freezing a provenance-aware clean plan."""
    body = await _clean_json_object_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    file_ids = _file_ids_or_error(body.get("file_ids", []))
    action = _action_or_error(body)
    if isinstance(action, JSONResponse):
        return action
    target_dir = _target_dir_or_error(action, body.get("target_dir"))
    local_action = _local_action_or_error(body)
    task_id = _task_id_or_error(body)
    if isinstance(file_ids, JSONResponse):
        return file_ids
    if isinstance(target_dir, JSONResponse):
        return target_dir
    if isinstance(local_action, JSONResponse):
        return local_action
    if isinstance(task_id, JSONResponse):
        return task_id
    task_error = await _ensure_explicit_task_results(task_id)
    if task_error is not None:
        return task_error

    plan_service = get_clean_plan_service()
    if plan_service is None:
        return JSONResponse(status_code=503, content=_error_response("dedup.clean.plan_service_unavailable", "清理计划服务不可用"))
    try:
        plan = await plan_service.preview(_clean_plan_request(file_ids, action, target_dir, local_action, task_id))
    except CleanPlanValidationError as exc:
        return _clean_plan_validation_response(exc)
    return _success_response(plan.to_dict() if hasattr(plan, "to_dict") else plan)


@router.post("/clean/execute", response_class=JSONResponse, response_model=None)
async def clean_execute(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """Compatibility alias for the UI: execute clean operation."""
    body = await _clean_json_object_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    plan_id = _plan_id_or_error(body)
    if isinstance(plan_id, JSONResponse):
        return plan_id

    from services.dedup.services.clean_executor import get_clean_executor
    from services.dedup.stores.clean_plan_store import CleanPlanRunning

    executor = get_clean_executor()
    if executor is None:
        return JSONResponse(status_code=503, content=_error_response("dedup.clean.executor_unavailable", "清理执行器不可用"))
    try:
        result = await executor.execute(plan_id)
    except KeyError:
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.plan_not_found", "清理计划不存在"))
    except CleanPlanRunning:
        return JSONResponse(status_code=409, content=_error_response("dedup.clean.plan_running", "清理计划正在执行"))
    return _success_response(result.to_dict() if hasattr(result, "to_dict") else result)


@router.post("/clean", response_class=JSONResponse, response_model=CleanResponse)
async def clean_files(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Execute clean operation on selected files."""
    log_fetch(logger, "执行清理操作")

    body = await _clean_json_object_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    file_ids = _file_ids_or_error(body.get("file_ids", []))
    action = _action_or_error(body)
    if isinstance(action, JSONResponse):
        return action
    target_dir = _target_dir_or_error(action, body.get("target_dir"))
    dry_run = _parse_dry_run_or_error(body.get("dry_run", False))
    task_id = _task_id_or_error(body)

    if isinstance(file_ids, JSONResponse):
        return file_ids
    if isinstance(target_dir, JSONResponse):
        return target_dir
    if isinstance(dry_run, JSONResponse):
        return dry_run
    if isinstance(task_id, JSONResponse):
        return task_id
    task_error = await _ensure_explicit_task_results(task_id)
    if task_error is not None:
        return task_error

    from services.dedup import CleanRequest, get_cleaner

    cleaner = get_cleaner()
    clean_request = CleanRequest(
        file_ids=file_ids,
        action=action,
        target_dir=target_dir,
        task_id=task_id,
    )

    try:
        if dry_run:
            # Preview mode - just return what would be cleaned
            result = await cleaner.preview_clean(clean_request)
        else:
            result = await cleaner.clean_files(clean_request)
    except OperationLogPersistenceError as exc:
        return _clean_error_response(exc) or JSONResponse(status_code=500, content=_error_response("dedup.clean.unhandled", str(exc)))

    return _clean_response_from_result(result, dry_run=dry_run)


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

    if task_id is not None:
        task_id = task_id.strip()
        if not task_id:
            return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))

    try:
        groups = await scanner.get_duplicate_groups(task_id)
    except Exception as exc:
        return JSONResponse(status_code=500, content=_error_response("dedup.clean.load_failed", str(exc)))
    if groups is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))

    export_payload = cleaner.export_duplicates(groups, include_recommended=include_recommended)
    try:
        return _success_response(json.loads(export_payload))
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        return JSONResponse(status_code=500, content=_error_response("dedup.clean.export_invalid_json", str(e)))
