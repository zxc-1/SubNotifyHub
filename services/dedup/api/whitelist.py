# -*- coding: utf-8 -*-
"""Whitelist API endpoints.

Endpoints:
- GET /whitelist - Get whitelist items
- POST /whitelist/file - Add a file to whitelist
- POST /whitelist/directory - Add a directory to whitelist
- DELETE /whitelist/{item_id} - Remove an item from whitelist
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["whitelist"])


@router.get("/whitelist", response_class=JSONResponse)
async def get_whitelist(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get whitelist items."""
    log_fetch(logger, f"获取白名单 - page={page}")
    
    try:
        from services.dedup import get_whitelist_manager
        
        manager = get_whitelist_manager()
        data = await manager.list_all()
        all_items = list(getattr(data, "items", []) or [])
        total = len(all_items)

        # 手动分页（服务层仅提供 list_all）
        start = (page - 1) * page_size
        end = start + page_size
        page_items = all_items[start:end]

        items_data = []
        for item in page_items:
            items_data.append({
                "item_id": item.item_id,
                "item_type": item.item_type,
                "path": item.path,
                "added_at": item.added_at,
                "reason": item.reason,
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
        logger.fail(f"获取白名单失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_WHITELIST_FAILED", str(e))
        )


@router.post("/whitelist/file", response_class=JSONResponse)
async def add_file_to_whitelist(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Add a file to whitelist."""
    log_fetch(logger, "添加文件到白名单")
    
    try:
        body = await request.json()
        # file_id is kept for backward compatibility; the current whitelist model
        # only stores path-level protection.
        file_id = body.get("file_id")
        path = body.get("path")
        reason = body.get("reason", "")
        
        if not path:
            return JSONResponse(
                status_code=400,
                content=_error_response("MISSING_PARAMS", "缺少 path 参数")
            )
        
        from services.dedup import get_whitelist_manager
        
        manager = get_whitelist_manager()
        item = await manager.add_file(str(file_id or ""), path, reason)
        
        return _success_response({
            "item_id": item.item_id,
            "item_type": item.item_type,
            "path": item.path,
            "added_at": item.added_at,
            "message": "文件已添加到白名单",
        })
        
    except Exception as e:
        logger.fail(f"添加文件到白名单失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("ADD_FILE_WHITELIST_FAILED", str(e))
        )


@router.post("/whitelist/directory", response_class=JSONResponse)
async def add_directory_to_whitelist(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Add a directory to whitelist."""
    log_fetch(logger, "添加目录到白名单")
    
    try:
        body = await request.json()
        path = body.get("path")
        reason = body.get("reason", "")
        
        if not path:
            return JSONResponse(
                status_code=400,
                content=_error_response("MISSING_PARAMS", "缺少 path 参数")
            )
        
        from services.dedup import get_whitelist_manager
        
        manager = get_whitelist_manager()
        item = await manager.add_directory(path, reason)
        
        return _success_response({
            "item_id": item.item_id,
            "item_type": item.item_type,
            "path": item.path,
            "added_at": item.added_at,
            "message": "目录已添加到白名单",
        })
        
    except Exception as e:
        logger.fail(f"添加目录到白名单失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("ADD_DIR_WHITELIST_FAILED", str(e))
        )


@router.delete("/whitelist/{item_id}", response_class=JSONResponse)
async def remove_from_whitelist(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Remove an item from whitelist."""
    log_fetch(logger, f"从白名单移除 - item_id={item_id}")
    
    try:
        from services.dedup import get_whitelist_manager
        
        manager = get_whitelist_manager()
        success = await manager.remove(item_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("ITEM_NOT_FOUND", f"白名单项 {item_id} 不存在")
            )
        
        return _success_response({
            "item_id": item_id,
            "removed": True,
            "message": "已从白名单移除",
        })
        
    except Exception as e:
        logger.fail(f"从白名单移除失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("REMOVE_WHITELIST_FAILED", str(e))
        )
