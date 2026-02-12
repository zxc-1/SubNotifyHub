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

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["files"])


@router.get("/files/{file_id}", response_class=JSONResponse)
async def get_file_detail(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get file detail with score breakdown.
    
    Requirements: 23.4
    """
    log_fetch(logger, f"获取文件详情 - file_id={file_id}")
    
    try:
        from services.dedup import get_file_ops_service
        
        service = get_file_ops_service()
        detail = await service.get_file_detail(file_id, task_id)
        
        if detail is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("FILE_NOT_FOUND", f"文件 {file_id} 不存在")
            )
        
        return _success_response({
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
            "score_breakdown": detail.score_breakdown,
            "subtitle_type": detail.subtitle_type,
            "mosaic_status": detail.mosaic_status,
            "studio": detail.studio,
            "hdr_type": detail.hdr_type,
            "audio_format": detail.audio_format,
            "release_group": detail.release_group,
            "group_id": detail.group_id,
            "group_title": detail.group_title,
            "thumbnail_url": detail.thumbnail_url,
        })
        
    except Exception as e:
        logger.fail(f"获取文件详情失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_FILE_DETAIL_FAILED", str(e))
        )


@router.post("/files/{file_id}/recommend", response_class=JSONResponse)
async def set_file_recommended(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Set file as recommended version.
    
    Requirements: 23.1, 23.5
    """
    log_fetch(logger, f"设置推荐版本 - file_id={file_id}")
    
    try:
        from services.dedup import get_file_ops_service
        
        service = get_file_ops_service()
        result = await service.set_recommended(file_id, task_id)
        
        if not result.success:
            return JSONResponse(
                status_code=400,
                content=_error_response("SET_RECOMMEND_FAILED", result.message)
            )
        
        return _success_response({
            "file_id": result.file_id,
            "group_id": result.group_id,
            "old_recommended_id": result.old_recommended_id,
            "new_reclaimable_size": result.new_reclaimable_size,
            "message": result.message,
        })
        
    except Exception as e:
        logger.fail(f"设置推荐版本失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("SET_RECOMMEND_FAILED", str(e))
        )


@router.post("/files/{file_id}/clean", response_class=JSONResponse)
async def clean_single_file(
    request: Request,
    file_id: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Clean a single file.
    
    Requirements: 23.2
    """
    log_fetch(logger, f"清理单个文件 - file_id={file_id}")
    
    try:
        body = await request.json()
        action = body.get("action", "move")
        target_dir = body.get("target_dir")
        task_id = body.get("task_id")
        
        from services.dedup import get_file_ops_service
        
        service = get_file_ops_service()
        result = await service.clean_file(file_id, action, target_dir, task_id)
        
        if not result.success:
            return JSONResponse(
                status_code=400,
                content=_error_response("CLEAN_FILE_FAILED", result.error_message or "清理失败")
            )
        
        return _success_response({
            "file_id": result.file_id,
            "action": result.action,
            "released_size": result.released_size,
            "target_path": result.target_path,
            "message": "文件已清理",
        })
        
    except Exception as e:
        logger.fail(f"清理单个文件失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("CLEAN_FILE_FAILED", str(e))
        )


@router.post("/files/{file_id}/whitelist", response_class=JSONResponse)
async def add_file_to_whitelist_by_id(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Add file to whitelist by file ID.
    
    Requirements: 23.3
    """
    log_fetch(logger, f"将文件加入白名单 - file_id={file_id}")
    
    try:
        from services.dedup import get_file_ops_service
        
        service = get_file_ops_service()
        success = await service.add_to_whitelist(file_id, task_id)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("FILE_NOT_FOUND", f"文件 {file_id} 不存在")
            )
        
        return _success_response({
            "file_id": file_id,
            "added": True,
            "message": "文件已加入白名单",
        })
        
    except Exception as e:
        logger.fail(f"将文件加入白名单失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("ADD_WHITELIST_FAILED", str(e))
        )


@router.get("/files/{file_id}/thumbnail", response_class=JSONResponse)
async def get_file_thumbnail(
    request: Request,
    file_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get file thumbnail URL.
    
    Requirements: 23.4
    """
    log_fetch(logger, f"获取文件缩略图 - file_id={file_id}")
    
    try:
        from services.dedup import get_file_ops_service
        
        service = get_file_ops_service()
        detail = await service.get_file_detail(file_id, task_id)
        
        if detail is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("FILE_NOT_FOUND", f"文件 {file_id} 不存在")
            )
        
        return _success_response({
            "file_id": file_id,
            "thumbnail_url": detail.thumbnail_url,
        })
        
    except Exception as e:
        logger.fail(f"获取文件缩略图失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_THUMBNAIL_FAILED", str(e))
        )
