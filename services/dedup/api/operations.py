# -*- coding: utf-8 -*-
"""Operation log API endpoints.

Endpoints:
- GET /operations - Get operation logs
- GET /operations/{op_id} - Get operation log detail
- POST /operations/{op_id}/undo - Undo an operation
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    GetOperationDetailResponse,
    GetOperationsResponse,
    UndoOperationResponse,
)
from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["operations"])

_ALLOWED_OPERATION_TYPES = {"move", "trash", "delete"}


def _operation_logs_load_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.operations.logs_load_failed", "操作日志读取失败，请检查操作日志存储权限或文件内容"),
    )


def _invalid_op_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.operations.invalid_op_id", "op_id 必须是非空字符串"))


def _normalize_op_id(op_id: str) -> str | None:
    normalized = op_id.strip()
    return normalized or None


@router.get("/operations", response_class=JSONResponse, response_model=GetOperationsResponse)
async def get_operation_logs(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    op_type: Optional[str] = Query(None, description="Filter by operation type"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get operation logs."""
    log_fetch(logger, f"获取操作日志 - page={page}")

    normalized_op_type = op_type.strip() if isinstance(op_type, str) else op_type
    if normalized_op_type == "":
        normalized_op_type = None
    if normalized_op_type is not None and normalized_op_type not in _ALLOWED_OPERATION_TYPES:
        return JSONResponse(
            status_code=400,
            content=_error_response("dedup.operations.invalid_op_type", f"不支持的操作类型: {normalized_op_type}"),
        )

    from services.dedup import get_operation_log_store

    store = get_operation_log_store()
    try:
        logs, total = await store.get_logs(
            page=page,
            page_size=page_size,
            op_type=normalized_op_type,
        )
    except Exception:
        return _operation_logs_load_failed_response()

    logs_data = []
    for log in logs:
        logs_data.append(
            {
                "op_id": log.op_id,
                "op_type": log.op_type,
                "file_count": log.file_count,
                "total_size": log.total_size,
                "status": log.status,
                "can_undo": log.can_undo,
                "created_at": log.created_at,
                "undone_at": log.undone_at,
            }
        )

    total_pages = (total + page_size - 1) // page_size

    return _success_response(
        {
            "logs": logs_data,
            "total_count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
    )


@router.get("/operations/{op_id}", response_class=JSONResponse, response_model=GetOperationDetailResponse)
async def get_operation_detail(
    request: Request,
    op_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get operation log detail."""
    log_fetch(logger, f"获取操作日志详情 - op_id={op_id}")
    normalized_op_id = _normalize_op_id(op_id)
    if normalized_op_id is None:
        return _invalid_op_id_response()

    from services.dedup import get_operation_log_store

    store = get_operation_log_store()
    try:
        log = await store.get_log(normalized_op_id)
    except Exception:
        return _operation_logs_load_failed_response()

    if log is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.operations.not_found", f"操作记录 {normalized_op_id} 不存在"))

    files_data = []
    for f in log.files:
        files_data.append(
            {
                "file_id": f.file_id,
                "original_path": f.original_path,
                "target_path": f.target_path,
                "size": f.size,
            }
        )

    return _success_response(
        {
            "op_id": log.op_id,
            "op_type": log.op_type,
            "file_count": log.file_count,
            "total_size": log.total_size,
            "status": log.status,
            "can_undo": log.can_undo,
            "created_at": log.created_at,
            "undone_at": log.undone_at,
            "error_message": log.error_message,
            "files": files_data,
        }
    )


@router.post("/operations/{op_id}/undo", response_class=JSONResponse, response_model=UndoOperationResponse)
async def undo_operation(
    request: Request,
    op_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Undo an operation."""
    log_fetch(logger, f"撤销操作 - op_id={op_id}")
    normalized_op_id = _normalize_op_id(op_id)
    if normalized_op_id is None:
        return _invalid_op_id_response()

    from services.dedup import get_operation_log_store

    store = get_operation_log_store()
    try:
        result = await store.undo_operation(normalized_op_id)
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.operations.undo_failed", "撤销操作失败，请检查操作日志存储状态"))

    if not result.success:
        if result.error_code == "not_found":
            return JSONResponse(status_code=404, content=_error_response("dedup.operations.not_found", result.error_message))
        elif result.error_code == "already_undone":
            return JSONResponse(status_code=409, content=_error_response("dedup.operations.already_undone", result.error_message))
        elif result.error_code == "not_undoable":
            return JSONResponse(status_code=409, content=_error_response("dedup.operations.not_undoable", result.error_message))
        else:
            return JSONResponse(status_code=409, content=_error_response("dedup.operations.undo_failed", result.error_message or "撤销操作失败"))

    return _success_response(
        {
            "op_id": normalized_op_id,
            "success": result.success,
            "restored_count": result.restored_count,
            "failed_count": result.failed_count,
            "error_message": result.error_message,
        }
    )
