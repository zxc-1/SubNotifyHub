# -*- coding: utf-8 -*-
"""Scan history API endpoints.

Endpoints:
- GET /scan/history - Get scan history
- GET /scan/history/{task_id} - Load scan history result
- DELETE /scan/history/{task_id} - Delete scan history record
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    DeleteScanHistoryResponse,
    GetScanHistoryResponse,
    LoadScanHistoryResponse,
)
from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["history"])
_VALID_HISTORY_STATUSES = {"completed", "failed", "cancelled"}


def _history_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.history.load_failed", "扫描历史读取失败，请检查扫描历史存储状态"))


def _history_persist_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.history.persist_failed", "扫描历史保存失败，请检查扫描历史存储状态"))


def _invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.history.invalid_task_id", "task_id 不能为空"))


def _normalize_task_id(task_id: str) -> str | None:
    normalized = task_id.strip()
    return normalized or None


def _normalize_status_filter(status: Optional[str]) -> str | None | JSONResponse:
    if status is None:
        return None
    normalized = status.strip().lower()
    if not normalized:
        return None
    if normalized not in _VALID_HISTORY_STATUSES:
        return JSONResponse(status_code=400, content=_error_response("dedup.history.invalid_status", "扫描历史状态无效"))
    return normalized


@router.get("/scan/history", response_class=JSONResponse, response_model=GetScanHistoryResponse)
async def get_scan_history(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    status: Optional[str] = Query(None, description="Filter by status"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get scan history."""
    log_fetch(logger, f"获取扫描历史 - page={page}")

    normalized_status = _normalize_status_filter(status)
    if isinstance(normalized_status, JSONResponse):
        return normalized_status

    from services.dedup import get_scan_store

    store = get_scan_store()
    try:
        entries, total = await store.list_history(
            page=page,
            page_size=page_size,
            status=normalized_status,
        )
    except Exception:
        return _history_load_failed_response()

    entries_data = []
    for entry in entries:
        entries_data.append(
            {
                "task_id": entry.task_id,
                "scan_time": entry.scan_time,
                "status": entry.status,
                "options": entry.options.to_dict(),
                "summary": entry.summary.to_dict(),
                "error_message": entry.error_message,
            }
        )

    total_pages = (total + page_size - 1) // page_size

    return _success_response(
        {
            "entries": entries_data,
            "total_count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
    )


@router.get("/scan/history/{task_id}", response_class=JSONResponse, response_model=LoadScanHistoryResponse)
async def load_scan_history(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Load scan history result."""
    log_fetch(logger, f"加载扫描历史结果 - task_id={task_id}")

    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _invalid_task_id_response()

    from services.dedup import get_scan_store

    store = get_scan_store()
    try:
        result = await store.load(normalized_task_id)
    except Exception:
        return _history_load_failed_response()

    if result is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.history.not_found", f"扫描记录 {normalized_task_id} 不存在"))

    # Convert groups to dict
    groups_data = []
    for g in result.groups:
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
                "is_exact_duplicate": g.is_exact_duplicate,
            }
        )

    return _success_response(
        {
            "task_id": result.task_id,
            "scan_time": result.scan_time,
            "status": result.status,
            "options": result.options.to_dict(),
            "summary": result.summary.to_dict(),
            "groups": groups_data,
            "error_message": result.error_message,
        }
    )


@router.delete("/scan/history/{task_id}", response_class=JSONResponse, response_model=DeleteScanHistoryResponse)
async def delete_scan_history(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Delete scan history record."""
    log_fetch(logger, f"删除扫描历史记录 - task_id={task_id}")

    normalized_task_id = _normalize_task_id(task_id)
    if normalized_task_id is None:
        return _invalid_task_id_response()

    from services.dedup import get_scan_store

    store = get_scan_store()
    try:
        success = await store.delete(normalized_task_id)
    except Exception:
        return _history_persist_failed_response()

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.history.not_found", f"扫描记录 {normalized_task_id} 不存在"))

    return _success_response(
        {
            "task_id": normalized_task_id,
            "deleted": True,
            "message": "扫描记录已删除",
        }
    )
