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

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["pending"])


@router.get("/pending", response_class=JSONResponse)
async def get_pending_queue(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    status: Optional[str] = Query(None, description="Filter by status"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get pending queue items."""
    log_fetch(logger, f"获取待确认队列 - page={page}")
    
    try:
        from services.dedup import get_pending_queue
        
        queue = get_pending_queue()
        items, total = await queue.list_pending(
            page=page,
            page_size=page_size,
            status=status,
        )
        
        items_data = []
        for item in items:
            items_data.append({
                "item_id": item.item_id,
                "new_file": item.new_file.to_dict(),
                "existing_files": [f.to_dict() for f in item.existing_files],
                "match_type": item.match_type,
                "similarity_score": item.similarity_score,
                "status": item.status,
                "created_at": item.created_at,
            })
        
        total_pages = (total + page_size - 1) // page_size
        
        return _success_response({
            "items": items_data,
            "total_count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        })
        
    except Exception as e:
        logger.fail(f"获取待确认队列失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_PENDING_FAILED", str(e))
        )


@router.post("/pending/{item_id}/approve", response_class=JSONResponse)
async def approve_pending_item(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Approve a pending item."""
    log_fetch(logger, f"确认待确认项 - item_id={item_id}")
    
    try:
        body = await request.json()
        action = body.get("action", "keep_new")
        
        from services.dedup import get_pending_queue
        
        queue = get_pending_queue()
        result = await queue.approve(item_id, action)
        
        if result is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("ITEM_NOT_FOUND", f"待确认项 {item_id} 不存在或已处理")
            )
        
        return _success_response({
            "item_id": result.item_id,
            "status": result.status,
            "resolved_action": result.resolved_action,
            "resolved_at": result.resolved_at,
            "message": "已确认",
        })
        
    except Exception as e:
        logger.fail(f"确认待确认项失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("APPROVE_FAILED", str(e))
        )


@router.post("/pending/{item_id}/reject", response_class=JSONResponse)
async def reject_pending_item(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Reject a pending item."""
    log_fetch(logger, f"拒绝待确认项 - item_id={item_id}")
    
    try:
        body = await request.json()
        add_to_whitelist = body.get("add_to_whitelist", False)
        
        from services.dedup import get_pending_queue
        
        queue = get_pending_queue()
        result = await queue.reject(item_id, add_to_whitelist)
        
        if result is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("ITEM_NOT_FOUND", f"待确认项 {item_id} 不存在或已处理")
            )
        
        return _success_response({
            "item_id": result.item_id,
            "status": result.status,
            "resolved_action": result.resolved_action,
            "resolved_at": result.resolved_at,
            "message": "已拒绝",
        })
        
    except Exception as e:
        logger.fail(f"拒绝待确认项失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("REJECT_FAILED", str(e))
        )


@router.post("/pending/batch/approve", response_class=JSONResponse)
async def batch_approve_pending(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Batch approve pending items."""
    log_fetch(logger, "批量确认待确认项")
    
    try:
        body = await request.json()
        item_ids = body.get("item_ids", [])
        action = body.get("action", "keep_new")
        
        if not item_ids:
            return JSONResponse(
                status_code=400,
                content=_error_response("NO_ITEMS", "未指定要确认的项")
            )
        
        from services.dedup import get_pending_queue
        
        queue = get_pending_queue()
        result = await queue.batch_approve(item_ids, action)
        
        return _success_response({
            "total": result["total"],
            "success_count": result["success_count"],
            "failed_count": result["failed_count"],
            "failed_ids": result["failed_ids"],
        })
        
    except Exception as e:
        logger.fail(f"批量确认失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("BATCH_APPROVE_FAILED", str(e))
        )


@router.post("/pending/batch/reject", response_class=JSONResponse)
async def batch_reject_pending(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Batch reject pending items."""
    log_fetch(logger, "批量拒绝待确认项")
    
    try:
        body = await request.json()
        item_ids = body.get("item_ids", [])
        add_to_whitelist = body.get("add_to_whitelist", False)
        
        if not item_ids:
            return JSONResponse(
                status_code=400,
                content=_error_response("NO_ITEMS", "未指定要拒绝的项")
            )
        
        from services.dedup import get_pending_queue
        
        queue = get_pending_queue()
        result = await queue.batch_reject(item_ids, add_to_whitelist)
        
        return _success_response({
            "total": result["total"],
            "success_count": result["success_count"],
            "failed_count": result["failed_count"],
            "failed_ids": result["failed_ids"],
        })
        
    except Exception as e:
        logger.fail(f"批量拒绝失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("BATCH_REJECT_FAILED", str(e))
        )
