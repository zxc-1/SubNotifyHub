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

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    AddWhitelistResponse,
    GetWhitelistResponse,
    RemoveWhitelistResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["whitelist"])


def _normalize_path(value: Any) -> str | None:
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    return value.strip()


def _is_root_directory_path(path: str) -> bool:
    return path.rstrip("/") == ""


def _is_safe_absolute_path(path: str) -> bool:
    return path.startswith("/") and ".." not in path.split("/")


def _whitelist_persist_failed_response() -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content=_error_response("dedup.whitelist.persist_failed", "白名单保存失败，请检查白名单存储状态"),
    )


@router.get("/whitelist", response_class=JSONResponse, response_model=GetWhitelistResponse)
async def get_whitelist(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get whitelist items."""
    log_fetch(logger, f"获取白名单 - page={page}")

    from services.dedup import get_whitelist_manager

    manager = get_whitelist_manager()
    try:
        data = await manager.list_all()
    except Exception:
        return _whitelist_persist_failed_response()
    all_items = list(getattr(data, "items", []) or [])
    total = len(all_items)

    # 手动分页（服务层仅提供 list_all）
    start = (page - 1) * page_size
    end = start + page_size
    page_items = all_items[start:end]

    items_data = []
    for item in page_items:
        items_data.append(
            {
                "item_id": item.item_id,
                "item_type": item.item_type,
                "path": item.path,
                "added_at": item.added_at,
                "reason": item.reason,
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


@router.post("/whitelist/file", response_class=JSONResponse, response_model=AddWhitelistResponse)
async def add_file_to_whitelist(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Add a file to whitelist."""
    log_fetch(logger, "添加文件到白名单")

    body = await _json_object_or_error(request)
    # file_id is kept for backward compatibility; the current whitelist model
    # only stores path-level protection.
    file_id = body.get("file_id")
    path = _normalize_path(body.get("path"))
    reason = body.get("reason", "")

    if path is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.invalid_path", "path 必须是非空字符串"))
    if not path:
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.missing_params", "缺少 path 参数"))
    if _is_root_directory_path(path) or path.endswith("/"):
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.invalid_path", "文件白名单不能指向根目录或目录路径"))
    if not _is_safe_absolute_path(path):
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.invalid_path", "文件白名单必须是安全的绝对路径"))

    from services.dedup import get_whitelist_manager

    manager = get_whitelist_manager()
    try:
        item = await manager.add_file(str(file_id or ""), path, reason)
    except Exception:
        return _whitelist_persist_failed_response()

    return _success_response(
        {
            "item_id": item.item_id,
            "item_type": item.item_type,
            "path": item.path,
            "added_at": item.added_at,
            "message": "文件已添加到白名单",
        }
    )


@router.post("/whitelist/directory", response_class=JSONResponse, response_model=AddWhitelistResponse)
async def add_directory_to_whitelist(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Add a directory to whitelist."""
    log_fetch(logger, "添加目录到白名单")

    body = await _json_object_or_error(request)
    path = _normalize_path(body.get("path"))
    reason = body.get("reason", "")

    if path is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.invalid_path", "path 必须是非空字符串"))
    if not path:
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.missing_params", "缺少 path 参数"))
    if _is_root_directory_path(path) or not _is_safe_absolute_path(path):
        return JSONResponse(status_code=400, content=_error_response("dedup.whitelist.invalid_path", "目录白名单必须是安全的绝对路径"))

    from services.dedup import get_whitelist_manager

    manager = get_whitelist_manager()
    try:
        item = await manager.add_directory(path, reason)
    except Exception:
        return _whitelist_persist_failed_response()

    return _success_response(
        {
            "item_id": item.item_id,
            "item_type": item.item_type,
            "path": item.path,
            "added_at": item.added_at,
            "message": "目录已添加到白名单",
        }
    )


@router.delete("/whitelist/{item_id}", response_class=JSONResponse, response_model=RemoveWhitelistResponse)
async def remove_from_whitelist(
    request: Request,
    item_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Remove an item from whitelist."""
    log_fetch(logger, f"从白名单移除 - item_id={item_id}")

    from services.dedup import get_whitelist_manager

    manager = get_whitelist_manager()
    try:
        success = await manager.remove(item_id)
    except Exception:
        return _whitelist_persist_failed_response()

    if not success:
        return _success_response(
            {
                "item_id": item_id,
                "removed": False,
                "message": "白名单项不存在，无需移除",
            }
        )

    return _success_response(
        {
            "item_id": item_id,
            "removed": True,
            "message": "已从白名单移除",
        }
    )
