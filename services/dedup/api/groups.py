# -*- coding: utf-8 -*-
"""Duplicate group API endpoints.

Endpoints:
- GET /groups - Get duplicate groups list with pagination, sorting and filtering
- GET /groups/{group_id} - Get duplicate group detail with all files
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    GetGroupDetailResponse,
    GetGroupsListResponse,
)
from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["groups"])


def _groups_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.groups.load_failed", "重复组读取失败，请检查扫描结果存储状态"))


def _groups_invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))


def _normalize_task_id(task_id: Optional[str]) -> Optional[str]:
    if task_id is None:
        return None
    normalized = task_id.strip()
    return normalized or None


def _normalize_media_type_filter(media_type: Optional[str]) -> Optional[str]:
    if media_type is None:
        return None
    normalized = media_type.strip().lower()
    if not normalized:
        return None
    if normalized == "series":
        return "tv"
    return normalized


def _match_type_filter_values(match_type: Optional[str]) -> set[str]:
    if match_type is None:
        return set()
    normalized = match_type.strip().lower()
    if not normalized:
        return set()
    if normalized in {"similar", "similarity"}:
        return {"similar", "similarity"}
    return {normalized}


@router.get("/groups", response_class=JSONResponse, response_model=GetGroupsListResponse)
async def get_duplicate_groups(
    request: Request,
    task_id: Optional[str] = Query(None, description="Task ID to get groups from"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    sort_by: str = Query("reclaimable_size", description="Sort field: reclaimable_size, file_count, score_diff, total_size"),
    sort_order: str = Query("desc", description="Sort order: asc or desc"),
    media_type: Optional[str] = Query(None, description="Filter by media type: movie, series, adult"),
    match_type: Optional[str] = Query(None, description="Filter by match type: exact, media_id, similarity"),
    path_filter: Optional[str] = Query(None, description="Filter by directory path (partial match)"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get duplicate groups list with pagination, sorting and filtering.

    Supports:
    - Sorting by: reclaimable_size, file_count, score_diff, total_size
    - Filtering by: media_type, match_type, path_filter
    - Pagination with page and page_size

    Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7
    """
    log_fetch(logger, f"获取重复组列表 - task_id={task_id}, page={page}, sort_by={sort_by}")
    normalized_task_id = _normalize_task_id(task_id)
    if task_id is not None and normalized_task_id is None:
        return _groups_invalid_task_id_response()

    from services.dedup import get_media_scanner

    scanner = get_media_scanner()

    # Get groups from scanner (uses latest task if task_id not specified)
    try:
        groups = await scanner.get_duplicate_groups(normalized_task_id)
    except Exception:
        return _groups_load_failed_response()

    if groups is None:
        return _success_response(
            {
                "groups": [],
                "total_count": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 0,
                "sort_by": sort_by,
                "sort_order": sort_order,
                "filters": {
                    "media_type": media_type,
                    "match_type": match_type,
                    "path_filter": path_filter,
                },
            }
        )

    # Apply filters
    filtered_groups = groups

    # Filter by media type (movie, series, adult)
    normalized_media_type = _normalize_media_type_filter(media_type)
    if normalized_media_type:
        filtered_groups = [g for g in filtered_groups if str(g.media_type).strip().lower() == normalized_media_type]

    # Filter by match type (exact, media_id, similarity)
    match_type_values = _match_type_filter_values(match_type)
    if match_type_values:
        filtered_groups = [g for g in filtered_groups if str(g.match_type).strip().lower() in match_type_values]

    # Filter by directory path (partial match on any file in the group)
    if path_filter:
        path_filter_lower = path_filter.lower()
        filtered_groups = [g for g in filtered_groups if any(path_filter_lower in f.path.lower() for f in g.files)]

    # Sort groups
    reverse = sort_order == "desc"
    if sort_by == "reclaimable_size":
        filtered_groups.sort(key=lambda g: g.reclaimable_size, reverse=reverse)
    elif sort_by == "file_count":
        filtered_groups.sort(key=lambda g: g.file_count, reverse=reverse)
    elif sort_by == "score_diff":
        # Score difference between best and worst
        filtered_groups.sort(
            key=lambda g: (g.best_score or 0) - (g.worst_score or 0),
            reverse=reverse,
        )
    elif sort_by == "total_size":
        filtered_groups.sort(key=lambda g: g.total_size, reverse=reverse)

    # Paginate
    total_count = len(filtered_groups)
    total_pages = (total_count + page_size - 1) // page_size
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    page_groups = filtered_groups[start_idx:end_idx]

    # Convert to dict
    groups_data = []
    for g in page_groups:
        groups_data.append(
            {
                "group_id": g.group_id,
                "media_title": g.media_title,
                "media_id": g.media_id,
                "media_type": g.media_type,
                "match_type": g.match_type,
                "file_count": g.file_count,
                "total_size": g.total_size,
                "reclaimable_size": g.reclaimable_size,
                "recommended_file_id": g.recommended_file_id,
                "best_score": g.best_score,
                "worst_score": g.worst_score,
                "is_exact_duplicate": g.is_exact_duplicate,
            }
        )

    return _success_response(
        {
            "groups": groups_data,
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "filters": {
                "media_type": media_type,
                "match_type": match_type,
                "path_filter": path_filter,
            },
        }
    )


@router.get("/groups/{group_id}", response_class=JSONResponse, response_model=GetGroupDetailResponse)
async def get_duplicate_group_detail(
    request: Request,
    group_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get duplicate group detail with all files and score breakdowns."""
    log_fetch(logger, f"获取重复组详情 - group_id={group_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if task_id is not None and normalized_task_id is None:
        return _groups_invalid_task_id_response()

    from services.dedup import get_media_scanner

    scanner = get_media_scanner()
    try:
        groups = await scanner.get_duplicate_groups(normalized_task_id)
    except Exception:
        return _groups_load_failed_response()

    if groups is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.groups.no_scan_result", "没有扫描结果"))

    # Find the group
    group = None
    for g in groups:
        if g.group_id == group_id:
            group = g
            break

    if group is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.groups.not_found", f"重复组 {group_id} 不存在"))

    # Convert files to dict with score breakdown
    files_data = []
    for f in group.files:
        file_data = {
            "file_id": f.file_id,
            "path": f.path,
            "name": f.name,
            "size": f.size,
            "sha1": f.sha1,
            "pick_code": f.pick_code,
            "resolution": f.resolution,
            "codec": f.codec,
            "source": f.source,
            "quality_score": f.quality_score,
            "is_recommended": f.is_recommended,
            "is_adult": f.is_adult,
            "data_source": f.data_source,
        }

        # Add score breakdown if available
        if f.score_breakdown:
            file_data["score_breakdown"] = {
                "total": f.score_breakdown.total,
                "details": f.score_breakdown.details,
            }

        # Add adult-specific fields
        if f.is_adult:
            file_data["subtitle_type"] = f.subtitle_type
            file_data["mosaic_status"] = f.mosaic_status
            file_data["studio"] = f.studio
        else:
            file_data["hdr_type"] = f.hdr_type
            file_data["audio_format"] = f.audio_format
            file_data["release_group"] = f.release_group

        files_data.append(file_data)

    return _success_response(
        {
            "group_id": group.group_id,
            "media_title": group.media_title,
            "media_id": group.media_id,
            "media_type": group.media_type,
            "match_type": group.match_type,
            "file_count": group.file_count,
            "total_size": group.total_size,
            "reclaimable_size": group.reclaimable_size,
            "recommended_file_id": group.recommended_file_id,
            "best_score": group.best_score,
            "worst_score": group.worst_score,
            "is_exact_duplicate": group.is_exact_duplicate,
            "files": files_data,
        }
    )
