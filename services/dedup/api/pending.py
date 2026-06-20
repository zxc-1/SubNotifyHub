# -*- coding: utf-8 -*-
"""Pending queue API endpoints.

Endpoints:
- GET /pending - Get pending queue items
- POST /pending/{item_id}/approve - Approve a pending item
- POST /pending/{item_id}/reject - Reject a pending item
- POST /pending/batch/approve - Batch approve pending items
- POST /pending/batch/reject - Batch reject pending items
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from core.exceptions.base import ConfigurationError

from ._schemas import (
    GetPendingListResponse,
    PendingBatchActionResponse,
    PendingItemActionResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["pending"])

_VALID_APPROVE_ACTIONS = {"keep_new", "keep_old", "merge"}
_VALID_BOOL_FLAG_STRINGS = {"1", "true", "yes", "on", "0", "false", "no", "off"}
_VALID_PENDING_STATUSES = {"pending", "approved", "rejected", "expired"}


def _pending_persist_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content=_error_response("dedup.pending.persist_failed", "待确认队列未保存，请检查队列存储权限或磁盘状态"),
    )


def _invalid_pending_action_response(action: Any) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.pending.invalid_action", f"不支持的确认操作: {action}"),
    )


def _parse_add_to_whitelist_flag(value: Any) -> bool | None:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _VALID_BOOL_FLAG_STRINGS:
            return parse_bool_flag(text, default=False)
    return None


def _invalid_add_to_whitelist_response() -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.pending.invalid_add_to_whitelist", "add_to_whitelist 必须是布尔值或布尔字符串"),
    )


def _invalid_pending_status_response(status: Any) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.pending.invalid_status", f"不支持的待确认状态筛选: {status}"),
    )


def _invalid_pending_item_id_response() -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content=_error_response("dedup.pending.invalid_item_id", "item_id 必须是非空字符串"),
    )


async def _json_body_or_empty(request: Request) -> Dict[str, Any]:
    """Return ``{}`` for intentionally empty POST bodies, but keep invalid JSON fail-fast."""
    raw = await request.body()
    if not raw:
        return {}
    return await _json_object_or_error(request)
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON_OBJECT_REQUIRED")
    return body


def _normalize_item_ids(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            return None
        item_id = item.strip()
        if not item_id:
            return None
        cleaned.append(item_id)
    return cleaned


@router.get("/pending", response_class=JSONResponse, response_model=GetPendingListResponse)
async def get_pending_queue(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    status: Optional[str] = Query(None, description="Filter by status"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get pending queue items."""
    log_fetch(logger, f"获取待确认队列 - page={page}")

    if not isinstance(status, str):
        status = None
    if status is not None:
        status = status.strip()
        if not status:
            status = None
        elif status not in _VALID_PENDING_STATUSES:
            return _invalid_pending_status_response(status)

    from services.dedup import get_pending_queue

    queue = get_pending_queue()
    try:
        items, total = await queue.list_pending(
            page=page,
            page_size=page_size,
            status=status,
        )
    except (ConfigurationError, OSError, sqlite3.Error):
        return _pending_persist_failed_response()

    items_data = []
    for item in items:
        items_data.append(
            {
                "item_id": item.item_id,
                "new_file": item.new_file.to_dict(),
                "existing_files": [f.to_dict() for f in item.existing_files],
                "match_type": item.match_type,
                "similarity_score": item.similarity_score,
                "status": item.status,
                "created_at": item.created_at,
            }
        )

    total_pages = (total + page_size - 1) // page_size

    return _success_response(
        {
            "items": items_data,
            "total_count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
    )


@router.post("/pending/batch/approve", response_class=JSONResponse, response_model=PendingBatchActionResponse)
async def batch_approve_pending(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Batch approve pending items."""
    log_fetch(logger, "批量确认待确认项")

    body = await _json_body_or_empty(request)
    item_ids = _normalize_item_ids(body.get("item_ids", []))
    action = body.get("action", "keep_new")

    if item_ids is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.pending.invalid_item_ids", "item_ids 必须是非空字符串列表"))
    if not item_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.pending.no_items", "未指定要确认的项"))
    if not isinstance(action, str) or action not in _VALID_APPROVE_ACTIONS:
        return _invalid_pending_action_response(action)

    from services.dedup import get_pending_queue

    queue = get_pending_queue()
    try:
        result = await queue.batch_approve(item_ids, action)
    except (ConfigurationError, OSError, sqlite3.Error):
        return _pending_persist_failed_response()

    return _success_response(
        {
            "total": result["total"],
            "success_count": result["success_count"],
            "failed_count": result["failed_count"],
            "failed_ids": result["failed_ids"],
        }
    )


@router.post("/pending/batch/reject", response_class=JSONResponse, response_model=PendingBatchActionResponse)
async def batch_reject_pending(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Batch reject pending items."""
    log_fetch(logger, "批量拒绝待确认项")

    body = await _json_body_or_empty(request)
    item_ids = _normalize_item_ids(body.get("item_ids", []))
    add_to_whitelist = _parse_add_to_whitelist_flag(body.get("add_to_whitelist", False))

    if item_ids is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.pending.invalid_item_ids", "item_ids 必须是非空字符串列表"))
    if not item_ids:
        return JSONResponse(status_code=400, content=_error_response("dedup.pending.no_items", "未指定要拒绝的项"))
    if add_to_whitelist is None:
        return _invalid_add_to_whitelist_response()

    from services.dedup import get_pending_queue
    from services.dedup.stores.pending_queue import PendingQueueError

    queue = get_pending_queue()
    try:
        result = await queue.batch_reject(item_ids, add_to_whitelist)
    except PendingQueueError as exc:
        return JSONResponse(status_code=503, content=_error_response("dedup.pending.whitelist_failed", str(exc)))
    except (ConfigurationError, OSError, sqlite3.Error):
        return _pending_persist_failed_response()

    return _success_response(
        {
            "total": result["total"],
            "success_count": result["success_count"],
            "failed_count": result["failed_count"],
            "failed_ids": result["failed_ids"],
        }
    )


@router.post("/pending/{item_id}/approve", response_class=JSONResponse, response_model=PendingItemActionResponse)
async def approve_pending_item(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Approve a pending item."""
    log_fetch(logger, f"确认待确认项 - item_id={item_id}")
    if not item_id.strip():
        return _invalid_pending_item_id_response()

    body = await _json_body_or_empty(request)
    action = body.get("action", "keep_new")
    if not isinstance(action, str) or action not in _VALID_APPROVE_ACTIONS:
        return _invalid_pending_action_response(action)

    from services.dedup import get_pending_queue

    queue = get_pending_queue()
    try:
        result = await queue.approve(item_id, action)
    except (ConfigurationError, OSError, sqlite3.Error):
        return _pending_persist_failed_response()

    if result is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.pending.not_found", f"待确认项 {item_id} 不存在或已处理"))

    return _success_response(
        {
            "item_id": result.item_id,
            "status": result.status,
            "resolved_action": result.resolved_action,
            "resolved_at": result.resolved_at,
            "message": "已确认",
        }
    )


@router.post("/pending/{item_id}/reject", response_class=JSONResponse, response_model=PendingItemActionResponse)
async def reject_pending_item(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Reject a pending item."""
    log_fetch(logger, f"拒绝待确认项 - item_id={item_id}")
    if not item_id.strip():
        return _invalid_pending_item_id_response()

    body = await _json_body_or_empty(request)
    add_to_whitelist = _parse_add_to_whitelist_flag(body.get("add_to_whitelist", False))
    if add_to_whitelist is None:
        return _invalid_add_to_whitelist_response()

    from services.dedup import get_pending_queue
    from services.dedup.stores.pending_queue import PendingQueueError

    queue = get_pending_queue()
    try:
        result = await queue.reject(item_id, add_to_whitelist)
    except PendingQueueError as exc:
        return JSONResponse(status_code=503, content=_error_response("dedup.pending.whitelist_failed", str(exc)))
    except (ConfigurationError, OSError, sqlite3.Error):
        return _pending_persist_failed_response()

    if result is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.pending.not_found", f"待确认项 {item_id} 不存在或已处理"))

    return _success_response(
        {
            "item_id": result.item_id,
            "status": result.status,
            "resolved_action": result.resolved_action,
            "resolved_at": result.resolved_at,
            "message": "已拒绝",
        }
    )
