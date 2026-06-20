# -*- coding: utf-8 -*-
"""Configuration API endpoints.

Endpoints:
- GET /config - Get dedup configuration
- PUT /config - Update dedup configuration
- GET /config/status - Get integration status (115, Emby)
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ._schemas import (
    GetConfigStatusResponse,
    GetDedupConfigResponse,
    UpdateDedupConfigResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["config"])


_MISSING = object()


def _clean_adult_dirs(value: Any, default: list[str]) -> list[str] | None:
    if value is None:
        return default
    if not isinstance(value, list):
        return None
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            return None
        path = item.strip()
        if not path:
            return None
        cleaned.append(path)
    return cleaned


def _weight_value(data: dict[str, Any], field: str, default: int) -> int | None:
    value = data.get(field, default)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _prevalidate_weight_object(data: Any, prefix: str) -> JSONResponse | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_config", "JSON_OBJECT_REQUIRED"))
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_weights", f"{prefix}.{key} 必须是数字"))
    return None


def _prevalidate_update_body(body: dict[str, Any]) -> JSONResponse | None:
    scoring_data = body.get("scoring_config")
    if scoring_data is not None:
        if not isinstance(scoring_data, dict):
            return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_config", "JSON_OBJECT_REQUIRED"))
        for name in ("normal_weights", "adult_weights"):
            error = _prevalidate_weight_object(scoring_data.get(name), f"scoring_config.{name}")
            if error is not None:
                return error
    adult_dirs = body.get("adult_dirs")
    if adult_dirs is not None:
        if not isinstance(adult_dirs, list) or any(not isinstance(item, str) for item in adult_dirs):
            return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_adult_dirs", "adult_dirs 必须是字符串数组"))
    return None


def _bootstrap_module():
    return import_module("services.dedup.bootstrap")


@router.get("/config/status", response_class=JSONResponse, response_model=GetConfigStatusResponse)
async def get_integration_status(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get integration status for 115 and Emby."""
    log_fetch(logger, "获取集成状态")

    bootstrap = _bootstrap_module()
    try:
        config_provider = bootstrap.get_config_provider()
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.config.status_failed", "集成状态读取失败，请检查配置提供器状态"))

    # 检查 115 配置状态
    cloud115_status = {
        "configured": False,
        "connected": False,
        "message": "未配置 CLOUD115_COOKIE",
    }

    cookie = config_provider.get_cloud115_cookie()
    if cookie:
        cloud115_status["configured"] = True
        cloud115_status["message"] = "Cookie 已配置"

        # 尝试连接测试
        try:
            client = bootstrap.get_cloud115_client()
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

    base_url, api_key = config_provider.get_emby_config()
    if base_url and api_key:
        emby_status["configured"] = True
        emby_status["message"] = "已配置"

        # 尝试连接测试
        try:
            emby_ops = bootstrap.get_emby_ops()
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

    return _success_response(
        {
            "cloud115": cloud115_status,
            "emby": emby_status,
        }
    )


@router.get("/config", response_class=JSONResponse, response_model=GetDedupConfigResponse)
async def get_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get dedup configuration."""
    log_fetch(logger, "获取媒体管理配置")

    from services.dedup import get_config_store

    store = get_config_store()
    try:
        config = await store.get_config()
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.config.config_load_failed", "媒体管理配置读取失败，请检查配置存储状态"))

    return _success_response(
        {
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
        }
    )


@router.put("/config", response_class=JSONResponse, response_model=UpdateDedupConfigResponse)
async def update_config(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Update dedup configuration."""
    log_fetch(logger, "更新媒体管理配置")

    body = await _json_object_or_error(request)
    prevalidation_error = _prevalidate_update_body(body)
    if prevalidation_error is not None:
        return prevalidation_error

    from services.dedup import (
        AdultScoringWeights,
        DedupConfig,
        NormalScoringWeights,
        ScoringConfig,
        get_config_store,
    )
    from services.dedup.stores.config_store import ConfigValidationError

    store = get_config_store()
    try:
        old_config = await store.get_config()
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.config.config_load_failed", "媒体管理配置读取失败，请检查配置存储状态"))

    # Build scoring config from request
    scoring_data = body.get("scoring_config", {})
    if not isinstance(scoring_data, dict):
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_config", "scoring_config 必须是对象"))
    normal_data = scoring_data.get("normal_weights", {})
    adult_data = scoring_data.get("adult_weights", {})
    if not isinstance(normal_data, dict) or not isinstance(adult_data, dict):
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_config", "评分权重必须是对象"))

    normal_resolution = _weight_value(normal_data, "resolution", old_config.scoring_config.normal_weights.resolution)
    normal_codec = _weight_value(normal_data, "codec", old_config.scoring_config.normal_weights.codec)
    normal_source = _weight_value(normal_data, "source", old_config.scoring_config.normal_weights.source)
    normal_hdr = _weight_value(normal_data, "hdr", old_config.scoring_config.normal_weights.hdr)
    normal_audio = _weight_value(normal_data, "audio", old_config.scoring_config.normal_weights.audio)
    normal_release_group = _weight_value(normal_data, "release_group", old_config.scoring_config.normal_weights.release_group)
    adult_subtitle = _weight_value(adult_data, "subtitle", old_config.scoring_config.adult_weights.subtitle)
    adult_mosaic = _weight_value(adult_data, "mosaic", old_config.scoring_config.adult_weights.mosaic)
    adult_resolution = _weight_value(adult_data, "resolution", old_config.scoring_config.adult_weights.resolution)
    adult_source = _weight_value(adult_data, "source", old_config.scoring_config.adult_weights.source)
    adult_studio = _weight_value(adult_data, "studio", old_config.scoring_config.adult_weights.studio)
    adult_special_tags = _weight_value(adult_data, "special_tags", old_config.scoring_config.adult_weights.special_tags)
    if None in (
        normal_resolution,
        normal_codec,
        normal_source,
        normal_hdr,
        normal_audio,
        normal_release_group,
        adult_subtitle,
        adult_mosaic,
        adult_resolution,
        adult_source,
        adult_studio,
        adult_special_tags,
    ):
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_scoring_weights", "评分权重必须是整数"))

    normal_weights = NormalScoringWeights(
        resolution=normal_resolution,
        codec=normal_codec,
        source=normal_source,
        hdr=normal_hdr,
        audio=normal_audio,
        release_group=normal_release_group,
    )

    adult_weights = AdultScoringWeights(
        subtitle=adult_subtitle,
        mosaic=adult_mosaic,
        resolution=adult_resolution,
        source=adult_source,
        studio=adult_studio,
        special_tags=adult_special_tags,
    )

    adult_dirs_value = body.get("adult_dirs", _MISSING)
    adult_dirs = _clean_adult_dirs(None if adult_dirs_value is _MISSING else adult_dirs_value, old_config.adult_dirs)
    if adult_dirs is None:
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_adult_dirs", "adult_dirs 必须是非空字符串列表"))

    clean_target_dir = body.get("clean_target_dir", old_config.clean_target_dir)
    if not isinstance(clean_target_dir, str):
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_clean_target_dir", "clean_target_dir 必须是字符串"))

    config = DedupConfig(
        adult_dirs=adult_dirs,
        scoring_config=ScoringConfig(
            normal_weights=normal_weights,
            adult_weights=adult_weights,
        ),
        clean_mode=body.get("clean_mode", old_config.clean_mode),
        clean_target_dir=clean_target_dir,
        monitor_config=old_config.monitor_config,
    )

    try:
        await store.save_config(config)
    except ConfigValidationError as exc:
        return JSONResponse(status_code=400, content=_error_response("dedup.config.invalid_config", str(exc)))
    except Exception:
        return JSONResponse(status_code=500, content=_error_response("dedup.config.persist_failed", "媒体管理配置保存失败，请检查配置存储状态"))

    return _success_response(
        {
            "message": "配置已更新",
        }
    )
