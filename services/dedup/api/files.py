# -*- coding: utf-8 -*-
"""Single file operations API endpoints.

Endpoints:
- GET /files/{file_id} - Get file detail with score breakdown
- POST /files/{file_id}/recommend - Set file as recommended version
- POST /files/{file_id}/clean - Clean a single file
- GET /files/{file_id}/thumbnail - Get file thumbnail URL
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from services.dedup.models.clean_plan import CleanRequest as CleanPlanRequest
from services.dedup.services.clean_plan_service import CleanPlanValidationError, get_clean_plan_service
from services.dedup.services.errors import OperationLogPersistenceError
from services.dedup.services.index_service import IndexUnavailableError

from ._schemas import (
    CleanFileResponse,
    GetFileDetailResponse,
    GetFileThumbnailResponse,
    SetFileRecommendedResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["files"])


_SCORE_DETAIL_FIELD_MAP = {
    "分辨率": "resolution_score",
    "编码": "codec_score",
    "来源": "source_score",
    "画质来源": "source_score",
    "HDR": "hdr_score",
    "音轨": "audio_score",
    "大小/发布组": "release_group_score",
    "字幕": "subtitle_score",
    "马赛克": "mosaic_score",
    "片商": "studio_score",
    "特殊标签": "special_tags_score",
}

_SCORE_BREAKDOWN_FIELDS = (
    "resolution_score",
    "codec_score",
    "source_score",
    "hdr_score",
    "audio_score",
    "release_group_score",
    "subtitle_score",
    "mosaic_score",
    "studio_score",
    "special_tags_score",
)


def _score_breakdown_payload(score_breakdown: Any, *, total: Optional[float]) -> Any:
    if score_breakdown is None:
        return None
    raw = score_breakdown.to_dict() if hasattr(score_breakdown, "to_dict") else score_breakdown
    if not isinstance(raw, dict):
        return raw
    details_raw = raw.get("details")
    details = details_raw if isinstance(details_raw, dict) else raw
    numeric_details = [float(v) for v in details.values() if isinstance(v, (int, float))]
    payload: Dict[str, Any] = {
        "total": raw.get("total", total if total is not None else sum(numeric_details)),
        "details": details,
    }
    for field in _SCORE_BREAKDOWN_FIELDS:
        payload[field] = raw.get(field, 0.0)
    for detail_key, field in _SCORE_DETAIL_FIELD_MAP.items():
        if payload.get(field) == 0.0 and isinstance(details.get(detail_key), (int, float)):
            payload[field] = details[detail_key]
    return payload


def _files_operation_log_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.files.operation_log_failed", "清理计划未保存，未执行任何清理，请检查计划存储状态"),
    )


def _files_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.files.load_failed", "文件索引读取失败，请检查扫描结果存储状态"))


def _files_invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_task_id", "task_id 必须是非空字符串"))


async def _files_json_object_or_response(request: Request) -> dict[str, Any] | JSONResponse:
    try:
        return await _json_object_or_error(request)
    except HTTPException as exc:
        if exc.status_code == 400 and exc.detail in {"INVALID_JSON", "JSON_OBJECT_REQUIRED"}:
            return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_json", "请求体必须是 JSON object"))
        raise


def _files_local_action_or_error(body: dict[str, Any]) -> str | JSONResponse:
    raw = body.get("local_action", "none")
    local_action = str(raw or "none").strip() or "none"
    if local_action not in {"none", "quarantine"}:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_local_action", "无效的本地清理方式"))
    return local_action


def _files_action_or_error(body: dict[str, Any]) -> str | JSONResponse:
    if "action" not in body:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_action", "必须显式指定清理方式"))
    action = str(body.get("action") or "").strip()
    if action not in {"move", "trash"}:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_action", f"无效的清理方式: {action}"))
    return action


def _files_target_dir_or_error(action: str, value: Any) -> str | None | JSONResponse:
    if action != "move":
        return str(value).strip() if value is not None else None
    if value is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.target_dir_required", "move 操作需要 target_dir"))
    if not isinstance(value, (str, int)):
        return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_target_dir", "target_dir 必须是目录 cid（整数）"))
    target_dir = str(value).strip()
    if not target_dir or not target_dir.isdecimal():
        return JSONResponse(status_code=400, content=_error_response("dedup.files.invalid_target_dir", "target_dir 必须是目录 cid（整数）"))
    return target_dir


def _files_plan_validation_response(exc: CleanPlanValidationError) -> JSONResponse:
    code_map = {
        "NO_SCAN_RESULT": ("dedup.files.no_scan_result", "没有扫描结果"),
        "PERMANENT_DELETE_UNSUPPORTED": ("dedup.files.invalid_action", "无效的清理方式"),
        "LOCAL_ACTION_INVALID": ("dedup.files.invalid_local_action", "无效的本地清理方式"),
        "TARGET_CID_REQUIRED": ("dedup.files.invalid_target_dir", "target_dir 必须是目录 cid（整数）"),
        "FILE_IDS_REQUIRED": ("dedup.files.not_found", "文件不存在"),
        "DUPLICATE_FILE_IDS": ("dedup.files.invalid_request", "文件 ID 不能重复"),
    }
    code, message = code_map.get(exc.code, ("dedup.files.invalid_plan", "清理计划请求无效"))
    status_code = 404 if exc.code == "NO_SCAN_RESULT" else 400
    return JSONResponse(status_code=status_code, content=_error_response(code, message))


def _normalize_optional_task_id(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _validate_optional_task_id(value: Any, *, present: bool) -> JSONResponse | None:
    if not present:
        return None
    if not isinstance(value, str) or not value.strip():
        return _files_invalid_task_id_response()
    return None


@router.get("/files/{file_id}", response_class=JSONResponse, response_model=GetFileDetailResponse)
async def get_file_detail(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get file detail with score breakdown.

    Requirements: 23.4
    """
    log_fetch(logger, f"获取文件详情 - file_id={file_id}")

    invalid_task_id_response = _validate_optional_task_id(task_id, present=task_id is not None)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    normalized_task_id = _normalize_optional_task_id(task_id)

    from services.dedup import get_index_service

    try:
        detail = await get_index_service().get_file_detail(normalized_task_id, file_id)
    except Exception:
        return _files_load_failed_response()

    if detail is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.files.not_found", f"文件 {file_id} 不存在"))

    return _success_response(
        {
            "file_id": detail.file_id,
            "path": detail.path,
            "name": detail.name,
            "size": detail.size,
            "sha1": detail.sha1,
            "pick_code": detail.pick_code,
            "resolution": detail.resolution,
            "codec": detail.codec,
            "source": detail.source,
            "quality_score": detail.quality_score,
            "is_recommended": detail.is_recommended,
            "is_adult": detail.is_adult,
            "data_source": detail.data_source,
            "score_breakdown": _score_breakdown_payload(detail.score_breakdown, total=detail.quality_score),
            "subtitle_type": detail.subtitle_type,
            "mosaic_status": detail.mosaic_status,
            "studio": detail.studio,
            "hdr_type": detail.hdr_type,
            "audio_format": detail.audio_format,
            "release_group": detail.release_group,
            "group_id": detail.group_id,
            "group_title": detail.group_title,
            "thumbnail_url": detail.thumbnail_url,
        }
    )


@router.post("/files/{file_id}/recommend", response_class=JSONResponse, response_model=SetFileRecommendedResponse)
async def set_file_recommended(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Set file as recommended version.

    Requirements: 23.1, 23.5
    """
    log_fetch(logger, f"设置推荐版本 - file_id={file_id}")

    from services.dedup import get_index_service

    invalid_task_id_response = _validate_optional_task_id(task_id, present=task_id is not None)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    normalized_task_id = _normalize_optional_task_id(task_id)

    # 写 SQL 索引：组详情 / 列表 / 清理计划都从这里读保留版本
    try:
        change = await get_index_service().set_recommended_file(normalized_task_id, file_id)
    except (IndexUnavailableError, sqlite3.Error):
        return JSONResponse(status_code=500, content=_error_response("dedup.files.set_recommend_failed", "保留版本没有保存，请检查扫描结果存储状态"))

    if change is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.files.not_found", f"文件 {file_id} 不存在"))

    return _success_response(
        {
            "file_id": change.file_id,
            "group_id": change.group_id,
            "old_recommended_id": change.old_recommended_id,
            "new_reclaimable_size": change.new_reclaimable_size,
            "message": "已设为推荐版本" if change.changed else "文件已是推荐版本",
        }
    )


@router.post("/files/{file_id}/clean", response_class=JSONResponse, response_model=CleanFileResponse)
async def clean_single_file(
    request: Request,
    file_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Clean a single file or create a provenance-aware single-file plan."""
    log_fetch(logger, f"清理单个文件 - file_id={file_id}")

    body = await _files_json_object_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    action = _files_action_or_error(body)
    if isinstance(action, JSONResponse):
        return action
    target_dir = _files_target_dir_or_error(action, body.get("target_dir"))
    if isinstance(target_dir, JSONResponse):
        return target_dir
    local_action = _files_local_action_or_error(body)
    if isinstance(local_action, JSONResponse):
        return local_action
    task_id = body.get("task_id")
    invalid_task_id_response = _validate_optional_task_id(task_id, present="task_id" in body)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    normalized_task_id = _normalize_optional_task_id(task_id if isinstance(task_id, str) else None)

    plan_service = get_clean_plan_service()
    if plan_service is None:
        return JSONResponse(
            status_code=503,
            content=_error_response("dedup.files.plan_service_unavailable", "清理计划服务不可用"),
        )
    try:
        plan = await plan_service.preview(
            CleanPlanRequest(
                file_ids=(file_id,),
                action=action,
                target_dir=target_dir,
                local_action=local_action,
                task_id=normalized_task_id,
            )
        )
    except CleanPlanValidationError as exc:
        return _files_plan_validation_response(exc)
    except OperationLogPersistenceError:
        return _files_operation_log_failed_response()
    return _success_response(plan.to_dict() if hasattr(plan, "to_dict") else plan)


@router.get("/files/{file_id}/thumbnail", response_class=JSONResponse, response_model=GetFileThumbnailResponse)
async def get_file_thumbnail(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get file thumbnail URL.

    Requirements: 23.4
    """
    log_fetch(logger, f"获取文件缩略图 - file_id={file_id}")

    invalid_task_id_response = _validate_optional_task_id(task_id, present=task_id is not None)
    if invalid_task_id_response is not None:
        return invalid_task_id_response
    normalized_task_id = _normalize_optional_task_id(task_id)

    from services.dedup import get_index_service

    try:
        detail = await get_index_service().get_file_detail(normalized_task_id, file_id)
    except Exception:
        return _files_load_failed_response()

    if detail is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.files.not_found", f"文件 {file_id} 不存在"))

    return _success_response(
        {
            "file_id": file_id,
            "thumbnail_url": detail.thumbnail_url,
        }
    )
