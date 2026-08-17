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

from services.dedup.models.clean_plan import CleanRequest as CleanPlanRequest
from services.dedup.services.clean_plan_service import CleanPlanValidationError, get_clean_plan_service

from ._schemas import CleanExecuteResponse, CleanPreviewResponse, CleanResponse, ExportDuplicatesResponse
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["clean"])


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
        "NO_SCAN_RESULT": ("dedup.clean.no_scan_result", "没有扫描结果"),
        "PERMANENT_DELETE_UNSUPPORTED": ("dedup.clean.invalid_action", "不支持永久删除"),
        "LOCAL_ACTION_INVALID": ("dedup.clean.invalid_local_action", "无效的本地清理方式"),
        "TARGET_CID_REQUIRED": ("dedup.clean.invalid_target_dir", "移动目标目录必须是有效目录 ID"),
    }
    code, message = code_map.get(exc.code, ("dedup.clean.invalid_plan", "清理计划请求无效"))
    status_code = 404 if exc.code == "NO_SCAN_RESULT" else 400
    return JSONResponse(status_code=status_code, content=_error_response(code, message))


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


async def _ensure_explicit_task_results(task_id: str | None, plan_service: Any) -> JSONResponse | None:
    if task_id is None:
        return None

    state_getter = getattr(plan_service, "index_state", None)
    if callable(state_getter):
        try:
            state = await state_getter(task_id)
        except Exception as exc:
            logger.fail(
                "❌ Dedup SQL index 状态读取失败：将回退到任务结果校验；建议检查 result index 状态。",
                task_id=task_id,
                error=type(exc).__name__,
                exc_info=True,
            )
            state = None
        state_task_id = str(getattr(state, "task_id", "") or "").strip()
        if getattr(state, "status", None) == "ready" and state_task_id == task_id:
            return None
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))

    # Compatibility for lightweight test doubles and integrations that have
    # not implemented the SQL index-state contract yet.
    from services.dedup.stores.task_store import get_task_store

    results = await get_task_store().get_results(task_id)
    if not results:
        return JSONResponse(status_code=404, content=_error_response("dedup.clean.no_scan_result", "没有扫描结果"))
    return None


def _clean_execution_failure_response(result: Any) -> JSONResponse | None:
    """Map executor failures to non-success HTTP contracts.

    The executor deliberately returns a ledger result so retries remain
    inspectable. The HTTP layer must not wrap a failed ledger in a 200 envelope,
    otherwise callers will display a false success and never retry/configure
    the missing remote client.
    """

    payload = result.to_dict() if hasattr(result, "to_dict") else result
    if not isinstance(payload, dict):
        return None
    items = payload.get("items") or []
    error_codes = {str(item.get("remote_error_code") or "").strip() for item in items if isinstance(item, dict)}
    if "REMOTE_CLIENT_UNAVAILABLE" in error_codes:
        return JSONResponse(
            status_code=503,
            content=_error_response("dedup.clean.remote_client_unavailable", "115 客户端不可用，请配置 CLOUD115_COOKIE 后重试"),
        )
    status = str(payload.get("status") or "").strip()
    if status == "expired":
        return JSONResponse(status_code=410, content=_error_response("dedup.clean.plan_expired", "清理计划已过期，请重新预览后再执行"))
    success_count = int(payload.get("success_count") or 0)
    failed_count = int(payload.get("failed_count") or 0)
    if success_count <= 0 and failed_count <= 0:
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.no_executable_items", "没有可执行的清理项"))
    if failed_count <= 0 and status not in {"partial", "remote_failed", "remote_unknown", "local_failed"}:
        return None
    if status in {"remote_failed", "remote_unknown", "partial"}:
        return JSONResponse(status_code=502, content=_error_response("dedup.clean.remote_failed", "115 源文件清理失败，请检查客户端和网盘状态"))
    return JSONResponse(status_code=500, content=_error_response("dedup.clean.local_failed", "本地 STRM 清理失败，请检查文件权限和隔离目录"))


# ---------------------------------------------------------------------------
# Compatibility aliases
# ---------------------------------------------------------------------------


@router.post("/clean/preview", response_class=JSONResponse, response_model=CleanPreviewResponse)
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
    plan_service = get_clean_plan_service()
    if plan_service is None:
        return JSONResponse(status_code=503, content=_error_response("dedup.clean.plan_service_unavailable", "清理计划服务不可用"))
    task_error = await _ensure_explicit_task_results(task_id, plan_service)
    if task_error is not None:
        return task_error
    try:
        plan = await plan_service.preview(_clean_plan_request(file_ids, action, target_dir, local_action, task_id))
    except CleanPlanValidationError as exc:
        return _clean_plan_validation_response(exc)
    return _success_response(plan.to_dict() if hasattr(plan, "to_dict") else plan)


@router.post("/clean/execute", response_class=JSONResponse, response_model=CleanExecuteResponse)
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
    failure = _clean_execution_failure_response(result)
    if failure is not None:
        return failure
    return _success_response(result.to_dict() if hasattr(result, "to_dict") else result)


@router.post("/clean", response_class=JSONResponse, response_model=CleanResponse)
async def clean_files(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Reject the legacy one-step destructive endpoint."""
    log_fetch(logger, "拒绝 legacy 一步清理操作")

    body = await _clean_json_object_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    return JSONResponse(
        status_code=410,
        content=_error_response(
            "dedup.clean.legacy_endpoint_disabled",
            "该一步清理接口已停用，请先调用 /clean/preview 确认计划，再使用 /clean/execute 执行",
        ),
    )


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
