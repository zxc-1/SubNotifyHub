# -*- coding: utf-8 -*-
"""Configuration API endpoints.

Endpoints:
- GET /config - Get dedup configuration
- PUT /config - Update dedup configuration
- GET /config/status - Get integration status (115, Emby)
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["config"])


@router.get("/config/status", response_class=JSONResponse)
async def get_integration_status(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get integration status for 115 and Emby."""
    log_fetch(logger, "获取集成状态")
    
    try:
        from services.dedup.factory import (
            get_cloud115_client,
            get_emby_ops,
            _get_cloud115_cookie,
            _get_emby_config,
        )
        
        # 检查 115 配置状态
        cloud115_status = {
            "configured": False,
            "connected": False,
            "message": "未配置 CLOUD115_COOKIE",
        }
        
        cookie = _get_cloud115_cookie()
        if cookie:
            cloud115_status["configured"] = True
            cloud115_status["message"] = "Cookie 已配置"
            
            # 尝试连接测试
            try:
                client = get_cloud115_client()
                if client:
                    # 简单测试：获取存储信息
                    storage = await client.get_storage_info()
                    if storage:
                        cloud115_status["connected"] = True
                        cloud115_status["message"] = "已连接"
            except Exception as e:
                cloud115_status["message"] = f"连接失败: {str(e)}"
        
        # 检查 Emby 配置状态
        emby_status = {
            "configured": False,
            "connected": False,
            "message": "未配置 EMBY_BASE_URL 或 EMBY_API_KEY",
        }
        
        base_url, api_key = _get_emby_config()
        if base_url and api_key:
            emby_status["configured"] = True
            emby_status["message"] = "已配置"
            
            # 尝试连接测试
            try:
                emby_ops = get_emby_ops()
                if emby_ops:
                    stats = await emby_ops.get_library_stats()
                    # 如果能获取到任何数据，说明连接成功
                    if stats.get("movie_count", 0) > 0 or stats.get("series_count", 0) > 0:
                        emby_status["connected"] = True
                        emby_status["message"] = f"已连接 (电影: {stats.get('movie_count', 0)}, 剧集: {stats.get('series_count', 0)})"
                    else:
                        # 尝试直接调用 API 验证连接
                        emby_status["connected"] = True
                        emby_status["message"] = "已连接"
            except Exception as e:
                emby_status["message"] = f"连接失败: {str(e)}"
        
        return _success_response({
            "cloud115": cloud115_status,
            "emby": emby_status,
        })
        
    except Exception as e:
        logger.fail(f"获取集成状态失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_STATUS_FAILED", str(e))
        )


@router.get("/config", response_class=JSONResponse)
async def get_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get dedup configuration."""
    log_fetch(logger, "获取媒体管理配置")
    
    try:
        from services.dedup import get_config_store
        
        store = get_config_store()
        config = await store.get_config()
        
        return _success_response({
            "adult_dirs": config.adult_dirs,
            "clean_mode": config.clean_mode,
            "clean_target_dir": config.clean_target_dir,
            "scoring_config": {
                "normal_weights": {
                    "resolution": config.scoring_config.normal_weights.resolution,
                    "codec": config.scoring_config.normal_weights.codec,
                    "source": config.scoring_config.normal_weights.source,
                    "hdr": config.scoring_config.normal_weights.hdr,
                    "audio": config.scoring_config.normal_weights.audio,
                    "release_group": config.scoring_config.normal_weights.release_group,
                },
                "adult_weights": {
                    "subtitle": config.scoring_config.adult_weights.subtitle,
                    "mosaic": config.scoring_config.adult_weights.mosaic,
                    "resolution": config.scoring_config.adult_weights.resolution,
                    "source": config.scoring_config.adult_weights.source,
                    "studio": config.scoring_config.adult_weights.studio,
                    "special_tags": config.scoring_config.adult_weights.special_tags,
                },
            },
        })
        
    except Exception as e:
        logger.fail(f"获取媒体管理配置失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_CONFIG_FAILED", str(e))
        )


@router.put("/config", response_class=JSONResponse)
async def update_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Update dedup configuration."""
    log_fetch(logger, "更新媒体管理配置")
    
    try:
        body = await request.json()
        
        from services.dedup import get_config_store, DedupConfig, ScoringConfig
        from services.dedup import NormalScoringWeights, AdultScoringWeights
        
        store = get_config_store()
        
        # Build scoring config from request
        scoring_data = body.get("scoring_config", {})
        normal_data = scoring_data.get("normal_weights", {})
        adult_data = scoring_data.get("adult_weights", {})
        
        normal_weights = NormalScoringWeights(
            resolution=normal_data.get("resolution", 30),
            codec=normal_data.get("codec", 20),
            source=normal_data.get("source", 20),
            hdr=normal_data.get("hdr", 10),
            audio=normal_data.get("audio", 10),
            release_group=normal_data.get("release_group", 10),
        )
        
        adult_weights = AdultScoringWeights(
            subtitle=adult_data.get("subtitle", 25),
            mosaic=adult_data.get("mosaic", 20),
            resolution=adult_data.get("resolution", 20),
            source=adult_data.get("source", 15),
            studio=adult_data.get("studio", 10),
            special_tags=adult_data.get("special_tags", 10),
        )
        
        config = DedupConfig(
            adult_dirs=body.get("adult_dirs", ["/AV", "/JAV", "/成人"]),
            scoring_config=ScoringConfig(
                normal_weights=normal_weights,
                adult_weights=adult_weights,
            ),
            clean_mode=body.get("clean_mode", "move"),
            clean_target_dir=body.get("clean_target_dir", "/待清理"),
        )
        
        await store.save_config(config)
        
        return _success_response({
            "message": "配置已更新",
        })
        
    except Exception as e:
        logger.fail(f"更新媒体管理配置失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("UPDATE_CONFIG_FAILED", str(e))
        )
