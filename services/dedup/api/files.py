# -*- coding: utf-8 -*-
"""Single file operations API endpoints.

Endpoints:
- GET /files/{file_id} - Get file detail with score breakdown
- POST /files/{file_id}/recommend - Set file as recommended version
- POST /files/{file_id}/clean - Clean a single file
- POST /files/{file_id}/whitelist - Add file to whitelist by file ID
- GET /files/{file_id}/thumbnail - Get file thumbnail URL
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    AddFileToWhitelistResponse,
    BatchAddFilesToWhitelistResponse,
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


async def _read_optional_body_task_id(request: Request) -> Optional[str]:
    """Read legacy JSON body task_id for single-file whitelist compatibility."""
    content_type = request.headers.get("content-type", "")
    if "application/json" not in content_type:
        return None
    try:
        body = await request.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    value = body.get("task_id")
    return value if isinstance(value, str) and value else None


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

    from services.dedup import get_file_ops_service

    service = get_file_ops_service()
    detail = await service.get_file_detail(file_id, task_id)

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

    from services.dedup import get_file_ops_service

    service = get_file_ops_service()
    result = await service.set_recommended(file_id, task_id)

    if not result.success:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.set_recommend_failed", result.message))

    return _success_response(
        {
            "file_id": result.file_id,
            "group_id": result.group_id,
            "old_recommended_id": result.old_recommended_id,
            "new_reclaimable_size": result.new_reclaimable_size,
            "message": result.message,
        }
    )


@router.post("/files/{file_id}/clean", response_class=JSONResponse, response_model=CleanFileResponse)
async def clean_single_file(
    request: Request,
    file_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Clean a single file.

    Requirements: 23.2
    """
    log_fetch(logger, f"清理单个文件 - file_id={file_id}")

    body = await _json_object_or_error(request)
    action = body.get("action", "move")
    target_dir = body.get("target_dir")
    task_id = body.get("task_id")

    from services.dedup import get_file_ops_service

    service = get_file_ops_service()
    result = await service.clean_file(file_id, action, target_dir, task_id)

    if not result.success:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.clean_failed", result.error_message or "清理失败"))

    return _success_response(
        {
            "file_id": result.file_id,
            "action": result.action,
            "released_size": result.released_size,
            "target_path": result.target_path,
            "message": "文件已清理",
        }
    )


@router.post("/files/{file_id}/whitelist", response_class=JSONResponse, response_model=AddFileToWhitelistResponse)
async def add_file_to_whitelist_by_id(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Add file to whitelist by file ID.

    Requirements: 23.3
    """
    log_fetch(logger, f"将文件加入白名单 - file_id={file_id}")

    from services.dedup import get_file_ops_service

    resolved_task_id = task_id or await _read_optional_body_task_id(request)
    service = get_file_ops_service()
    success = await service.add_to_whitelist(file_id, resolved_task_id)

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.files.not_found", f"文件 {file_id} 不存在"))

    return _success_response(
        {
            "file_id": file_id,
            "added": True,
            "message": "文件已加入白名单",
        }
    )


@router.post("/files/whitelist/batch", response_class=JSONResponse, response_model=BatchAddFilesToWhitelistResponse)
async def add_files_to_whitelist_batch(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Batch add multiple files to whitelist.

    Body: ``{"file_ids": ["..."], "task_id": "..." (optional)}``
    """
    log_fetch(logger, "批量将文件加入白名单")

    body = await _json_object_or_error(request)
    file_ids = body.get("file_ids") or []
    task_id = body.get("task_id")

    if not isinstance(file_ids, list) or not file_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.files.no_files", "未指定要加白的文件"))

    from services.dedup import get_file_ops_service

    service = get_file_ops_service()
    result = await service.add_files_to_whitelist_batch(file_ids, task_id)

    return _success_response(
        {
            "success_count": result["success_count"],
            "failed_count": result["failed_count"],
            "failed_ids": result["failed_ids"],
            "message": f"已加白 {result['success_count']}/{len(file_ids)} 个",
        }
    )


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

    from services.dedup import get_file_ops_service

    service = get_file_ops_service()
    detail = await service.get_file_detail(file_id, task_id)

    if detail is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.files.not_found", f"文件 {file_id} 不存在"))

    return _success_response(
        {
            "file_id": file_id,
            "thumbnail_url": detail.thumbnail_url,
        }
    )
