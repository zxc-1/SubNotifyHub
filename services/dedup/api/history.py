# -*- coding: utf-8 -*-
"""Scan history API endpoints.

Endpoints:
- GET /scan/history - Get scan history
- GET /scan/history/{task_id} - Load scan history result
- DELETE /scan/history/{task_id} - Delete scan history record
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["history"])


@router.get("/scan/history", response_class=JSONResponse)
async def get_scan_history(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    status: Optional[str] = Query(None, description="Filter by status"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get scan history."""
    log_fetch(logger, f"获取扫描历史 - page={page}")
    
    try:
        from services.dedup import get_scan_store
        
        store = get_scan_store()
        entries, total = await store.list_history(
            page=page,
            page_size=page_size,
            status=status,
        )
        
        entries_data = []
        for entry in entries:
            entries_data.append({
                "task_id": entry.task_id,
                "scan_time": entry.scan_time,
                "status": entry.status,
                "options": entry.options.to_dict(),
                "summary": entry.summary.to_dict(),
                "error_message": entry.error_message,
            })
        
        total_pages = (total + page_size - 1) // page_size
        
        return _success_response({
            "entries": entries_data,
            "total_count": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        })
        
    except Exception as e:
        logger.fail(f"获取扫描历史失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_SCAN_HISTORY_FAILED", str(e))
        )


@router.get("/scan/history/{task_id}", response_class=JSONResponse)
async def load_scan_history(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Load scan history result."""
    log_fetch(logger, f"加载扫描历史结果 - task_id={task_id}")
    
    try:
        from services.dedup import get_scan_store
        
        store = get_scan_store()
        result = await store.load(task_id)
        
        if result is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("HISTORY_NOT_FOUND", f"扫描记录 {task_id} 不存在")
            )
        
        # Convert groups to dict
        groups_data = []
        for g in result.groups:
            groups_data.append({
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
            })
        
        return _success_response({
            "task_id": result.task_id,
            "scan_time": result.scan_time,
            "status": result.status,
            "options": result.options.to_dict(),
            "summary": result.summary.to_dict(),
            "groups": groups_data,
            "error_message": result.error_message,
        })
        
    except Exception as e:
        logger.fail(f"加载扫描历史结果失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("LOAD_SCAN_HISTORY_FAILED", str(e))
        )


@router.delete("/scan/history/{task_id}", response_class=JSONResponse)
async def delete_scan_history(
    request: Request,
    task_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Delete scan history record."""
    log_fetch(logger, f"删除扫描历史记录 - task_id={task_id}")
    
    try:
        from services.dedup import get_scan_store
        
        store = get_scan_store()
        success = await store.delete(task_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("HISTORY_NOT_FOUND", f"扫描记录 {task_id} 不存在")
            )
        
        return _success_response({
            "task_id": task_id,
            "deleted": True,
            "message": "扫描记录已删除",
        })
        
    except Exception as e:
        logger.fail(f"删除扫描历史记录失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("DELETE_SCAN_HISTORY_FAILED", str(e))
        )
