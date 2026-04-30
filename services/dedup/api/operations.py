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

from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["operations"])


@router.get("/operations", response_class=JSONResponse)
async def get_operation_logs(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    op_type: Optional[str] = Query(None, description="Filter by operation type"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get operation logs."""
    log_fetch(logger, f"获取操作日志 - page={page}")

    try:
        from services.dedup import get_operation_log_store

        store = get_operation_log_store()
        logs, total = await store.get_logs(
            page=page,
            page_size=page_size,
            op_type=op_type,
        )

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

    except Exception as e:
        logger.fail(f"获取操作日志失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("GET_OPERATIONS_FAILED", str(e)))


@router.get("/operations/{op_id}", response_class=JSONResponse)
async def get_operation_detail(
    request: Request,
    op_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get operation log detail."""
    log_fetch(logger, f"获取操作日志详情 - op_id={op_id}")

    try:
        from services.dedup import get_operation_log_store

        store = get_operation_log_store()
        log = await store.get_log(op_id)

        if log is None:
            return JSONResponse(status_code=404, content=_error_response("OP_NOT_FOUND", f"操作记录 {op_id} 不存在"))

        files_data = []
        for f in log.files:
            files_data.append(
                {
                    "file_id": f.file_id,
                    "original_path": f.original_path,
                    "target_path": f.target_path,
                    "size": f.size,
                    "status": f.status,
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

    except Exception as e:
        logger.fail(f"获取操作日志详情失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("GET_OPERATION_DETAIL_FAILED", str(e)))


@router.post("/operations/{op_id}/undo", response_class=JSONResponse)
async def undo_operation(
    request: Request,
    op_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Undo an operation."""
    log_fetch(logger, f"撤销操作 - op_id={op_id}")

    try:
        from services.dedup import get_operation_log_store

        store = get_operation_log_store()
        result = await store.undo_operation(op_id)

        if not result.success and "不存在" in result.error_message:
            return JSONResponse(status_code=404, content=_error_response("OP_NOT_FOUND", result.error_message))
        if not result.success:
            return JSONResponse(status_code=409, content=_error_response("UNDO_FAILED", result.error_message or "撤销操作失败"))

        return _success_response(
            {
                "op_id": result.op_id,
                "success": result.success,
                "restored_count": result.restored_count,
                "failed_count": result.failed_count,
                "error_message": result.error_message,
            }
        )

    except Exception as e:
        logger.fail(f"撤销操作失败: {e}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
        return JSONResponse(status_code=500, content=_error_response("UNDO_FAILED", str(e)))
