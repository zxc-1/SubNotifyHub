# -*- coding: utf-8 -*-
"""Duplicate group API endpoints.

Endpoints:
- GET /groups - Get duplicate groups list with pagination, sorting and filtering
- POST /groups/media - Lazy-resolve TMDB title/year/rating/poster for groups by media_lookup_id
- GET /groups/media/image - Lazy-load a TMDB poster/backdrop through poster_cache (302 redirect)
- GET /groups/{group_id} - Get duplicate group detail with all files
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from ._schemas import (
    GetGroupDetailResponse,
    GetGroupMediaResponse,
    GetGroupsListResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["groups"])

# 一页最多 50 组，前端按页批量反查；去重后超出直接拒绝，避免一次请求把 TMDB 打满。
_MAX_GROUP_MEDIA_IDS = 50


def _groups_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.groups.load_failed", "重复组读取失败，请检查扫描结果存储状态"))


def _groups_invalid_task_id_response() -> JSONResponse:
    return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 必须是非空字符串"))


def _normalize_task_id(task_id: Optional[str]) -> Optional[str]:
    if task_id is None:
        return None
    normalized = task_id.strip()
    return normalized or None


def _normalize_media_type_filter(media_type: Optional[str]) -> Optional[str]:
    if media_type is None:
        return None
    normalized = media_type.strip().lower()
    if not normalized:
        return None
    if normalized == "series":
        return "tv"
    return normalized


def _match_type_filter_values(match_type: Optional[str]) -> set[str]:
    if match_type is None:
        return set()
    normalized = match_type.strip().lower()
    if not normalized:
        return set()
    if normalized in {"similar", "similarity"}:
        return {"similar", "similarity"}
    return {normalized}


def _api_prefix_from_request(request: Request) -> str:
    path = request.url.path
    if path.startswith("/api/dedup"):
        return "/api/dedup"
    return "/admin/api/dedup"


def _strm_match_for_path(path: str) -> Any:
    from services.dedup.services.strm_resolver import get_default_strm_resolver

    return get_default_strm_resolver().resolve(path)


def _display_path_for_file(file_obj: Any) -> str:
    match = _strm_match_for_path(str(getattr(file_obj, "path", "") or ""))
    if match and match.strm_path:
        return match.strm_path
    return file_obj.path


async def _fetch_tmdb_poster_url(media_type: str, tmdb_id: str) -> Optional[str]:
    from notifier.metadata.tmdb_client import fetch_tmdb_poster_by_id

    return await fetch_tmdb_poster_by_id(media_type, tmdb_id)


def _effective_media_type_for_group(group: Any) -> str:
    raw_type = str(getattr(group, "media_type", "") or "").strip().lower()
    if raw_type == "adult":
        return "adult"
    if raw_type in {"tv", "series"}:
        return "tv"
    marker_sources = [str(getattr(group, "media_title", "") or ""), str(getattr(group, "media_id", "") or "")]
    for file_obj in getattr(group, "files", []) or []:
        marker_sources.extend((str(getattr(file_obj, "name", "") or ""), str(getattr(file_obj, "path", "") or "")))
    if any(_episode_marker_from_path(source) for source in marker_sources):
        return "tv"
    return "movie"


async def _poster_url_for_group(group: Any, *, api_prefix: str) -> Optional[str]:
    from services.dedup.services.strm_resolver import poster_url_for_path

    files = list(getattr(group, "files", []) or [])
    recommended_id = str(getattr(group, "recommended_file_id", "") or "")
    ordered_files = sorted(files, key=lambda f: 0 if recommended_id and getattr(f, "file_id", "") == recommended_id else 1)
    for file_obj in ordered_files:
        match = _strm_match_for_path(str(getattr(file_obj, "path", "") or ""))
        if match and match.poster_path:
            return poster_url_for_path(match.poster_path, api_prefix=api_prefix)
    media_id = str(getattr(group, "media_id", "") or "")
    tmdb_match = re.match(r"tmdb:(\d+)", media_id, flags=re.IGNORECASE)
    if not tmdb_match:
        return None
    media_type = _effective_media_type_for_group(group)
    if media_type == "adult":
        media_type = "movie"
    return await _fetch_tmdb_poster_url(media_type, tmdb_match.group(1))


def _episode_marker_from_path(path: str) -> str:
    """从路径提取 SxxExx 集号标记（大写规整）。剧集整部共用一个 tmdbid，
    合并键必须带上集号，否则不同集数会被当成同一作品错误合并成假重复组。"""
    match = re.search(r"[Ss](\d{1,3})[\s._-]*[Ee](\d{1,4})", str(path or ""))
    if not match:
        return ""
    return f"S{int(match.group(1)):02d}E{int(match.group(2)):02d}"


def _resolved_media_id_for_file(file_obj: Any) -> str:
    media_id = str(getattr(file_obj, "media_id", "") or "").strip()
    match = _strm_match_for_path(str(getattr(file_obj, "path", "") or ""))
    if media_id:
        base_id = media_id
        marker_source = match.strm_path if match else str(getattr(file_obj, "path", "") or "")
    else:
        if not match:
            return ""
        tmdb_match = re.search(r"\[tmdbid=(\d+)\]", match.strm_path)
        if not tmdb_match:
            return ""
        base_id = f"tmdb:{tmdb_match.group(1)}"
        marker_source = match.strm_path
    # 仅在剧集（路径含 SxxExx）时按集号细分；电影无集号，合并键保持不变。
    episode = _episode_marker_from_path(marker_source)
    if episode:
        return f"{base_id}|{episode}"
    return base_id


def _resolved_media_id_for_group(group: Any) -> str:
    media_id = str(getattr(group, "media_id", "") or "").strip()
    if media_id:
        return media_id
    for file_obj in getattr(group, "files", []) or []:
        file_media_id = _resolved_media_id_for_file(file_obj)
        if file_media_id:
            return file_media_id
    return ""


def _coalesce_groups_by_resolved_media_id(groups: Any) -> list[Any]:
    from services.dedup.models import DuplicateGroup

    buckets: dict[str, list[Any]] = {}
    passthrough: list[Any] = []
    for group in copy.deepcopy(list(groups or [])):
        media_id = _resolved_media_id_for_group(group)
        if media_id:
            buckets.setdefault(media_id, []).append(group)
        else:
            passthrough.append(group)

    merged: list[Any] = []
    for media_id, bucket in buckets.items():
        if len(bucket) == 1:
            group = bucket[0]
            group.media_id = group.media_id or media_id
            merged.append(group)
            continue
        merged.append(_merge_duplicate_group_bucket(media_id, bucket, DuplicateGroup))
    return passthrough + merged


def _merge_duplicate_group_bucket(media_id: str, groups: list[Any], group_cls: Any) -> Any:
    files_by_key: dict[str, Any] = {}
    for group in groups:
        for file_obj in getattr(group, "files", []) or []:
            key = str(getattr(file_obj, "file_id", "") or getattr(file_obj, "path", "") or id(file_obj))
            files_by_key.setdefault(key, file_obj)

    files = list(files_by_key.values())
    recommended = max(files, key=lambda f: (float(getattr(f, "quality_score", 0.0) or 0.0), int(getattr(f, "size", 0) or 0)), default=None)
    recommended_file_id = str(getattr(recommended, "file_id", "") or "") if recommended else ""
    for file_obj in files:
        file_obj.media_id = getattr(file_obj, "media_id", None) or media_id
        file_obj.is_recommended = bool(recommended_file_id and getattr(file_obj, "file_id", "") == recommended_file_id)

    total_size = sum(int(getattr(file_obj, "size", 0) or 0) for file_obj in files)
    recommended_size = int(getattr(recommended, "size", 0) or 0) if recommended else 0
    scores = [float(getattr(file_obj, "quality_score", 0.0) or 0.0) for file_obj in files]
    first = groups[0]
    return group_cls(
        group_id=f"merged-{media_id.replace(':', '-')}",
        media_title=getattr(first, "media_title", "") or "未知",
        media_id=media_id,
        media_type=(
            "adult"
            if any(_effective_media_type_for_group(group) == "adult" for group in groups)
            else ("tv" if any(_effective_media_type_for_group(group) == "tv" for group in groups) else "movie")
        ),
        match_type="media_id",
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=max(0, total_size - recommended_size),
        files=files,
        recommended_file_id=recommended_file_id,
        best_score=max(scores) if scores else 0.0,
        worst_score=min(scores) if scores else 0.0,
        is_exact_duplicate=False,
    )


async def _load_groups_snapshot(scanner: Any, task_id: Optional[str]) -> tuple[Any, Optional[str]]:
    loader = getattr(scanner, "get_duplicate_groups_with_task_id", None)
    if callable(loader):
        return await loader(task_id)

    groups = await scanner.get_duplicate_groups(task_id)
    if task_id is not None:
        return groups, task_id

    latest_task_id_loader = getattr(scanner, "get_latest_completed_task_id", None)
    if callable(latest_task_id_loader):
        return groups, await latest_task_id_loader()
    return groups, None


@router.get("/groups", response_class=JSONResponse, response_model=GetGroupsListResponse)
async def get_duplicate_groups(
    request: Request,
    task_id: Optional[str] = Query(None, description="Task ID to get groups from"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    sort_by: str = Query("reclaimable_size", description="Sort field: reclaimable_size, file_count, score_diff, total_size"),
    sort_order: str = Query("desc", description="Sort order: asc or desc"),
    media_type: Optional[str] = Query(None, description="Filter by media type: movie, series, adult"),
    match_type: Optional[str] = Query(None, description="Filter by match type: exact, media_id, similarity"),
    path_filter: Optional[str] = Query(None, description="Filter by directory path (partial match)"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get duplicate groups list with pagination, sorting and filtering.

    Supports:
    - Sorting by: reclaimable_size, file_count, score_diff, total_size
    - Filtering by: media_type, match_type, path_filter
    - Pagination with page and page_size

    Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7
    """
    log_fetch(logger, f"获取重复组列表 - task_id={task_id}, page={page}, sort_by={sort_by}")
    normalized_task_id = _normalize_task_id(task_id)
    if task_id is not None and normalized_task_id is None:
        return _groups_invalid_task_id_response()

    try:
        from services.dedup import get_index_service

        data = await get_index_service().list_groups(
            task_id=normalized_task_id,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
            media_type=media_type,
            match_type=match_type,
            path_filter=path_filter,
            api_prefix=_api_prefix_from_request(request),
        )
    except Exception:
        return _groups_load_failed_response()
    return _success_response(data)


async def _group_media_body_or_response(request: Request) -> dict[str, Any] | JSONResponse:
    try:
        return await _json_object_or_error(request)
    except HTTPException as exc:
        if exc.status_code == 400 and exc.detail in {"INVALID_JSON", "JSON_OBJECT_REQUIRED"}:
            return JSONResponse(status_code=400, content=_error_response("dedup.groups.invalid_json", "请求体必须是 JSON object"))
        raise


def _group_media_ids_or_response(body: dict[str, Any]) -> list[str] | JSONResponse:
    raw_ids = body.get("media_ids")
    if not isinstance(raw_ids, list) or not all(isinstance(item, str) for item in raw_ids):
        return JSONResponse(status_code=400, content=_error_response("dedup.groups.invalid_media_ids", "media_ids 必须是字符串数组"))
    media_ids = list(dict.fromkeys(raw_ids))
    if len(media_ids) > _MAX_GROUP_MEDIA_IDS:
        return JSONResponse(
            status_code=400,
            content=_error_response("dedup.groups.too_many_media_ids", f"media_ids 去重后最多 {_MAX_GROUP_MEDIA_IDS} 个，当前 {len(media_ids)} 个"),
        )
    return media_ids


@router.post("/groups/media", response_class=JSONResponse, response_model=GetGroupMediaResponse)
async def resolve_group_media(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    """按 media_id 批量反查重复组的片名 / 年份 / 评分 / 海报（懒加载，纯展示）。

    GET /groups 不访问远端；前端拿到列表后按页调用本接口。每个请求的 media_id 都有一项结果，
    单个 id 反查失败或 TMDB 未配置时该项 ``matched=false``，整体仍返回 200。
    """
    body = await _group_media_body_or_response(request)
    if isinstance(body, JSONResponse):
        return body
    media_ids = _group_media_ids_or_response(body)
    if isinstance(media_ids, JSONResponse):
        return media_ids
    log_fetch(logger, f"反查重复组媒体信息 - 数量={len(media_ids)}")

    from services.dedup.services.group_media_enrichment import media_info_payload, resolve_group_media_infos

    infos = await resolve_group_media_infos(media_ids)
    return _success_response({"items": media_info_payload(infos, api_prefix=_api_prefix_from_request(request))})


@router.get("/groups/media/image", response_class=RedirectResponse, response_model=None)
async def get_group_media_image(
    request: Request,
    media_id: str = Query(..., description="反查键，与 POST /groups/media 的键一致"),
    variant: str = Query(..., description="poster 或 backdrop"),
    user: str = Depends(get_admin_user),
) -> Any:
    """重复组 TMDB 海报 / 背景图的懒加载入口：每次加载都暖进 poster_cache 并重定向到本地 URL。

    已缓存时暖图只是一次 stat；缓存文件被淘汰后会重新下载，图片不会 404。暖图失败重定向到 TMDB 图床，
    TMDB 没有该图时 404（前端退回类型占位图）。
    """
    del user
    if variant not in {"poster", "backdrop"}:
        return JSONResponse(status_code=400, content=_error_response("dedup.groups.invalid_media_image_variant", "variant 只能是 poster 或 backdrop"))

    from services.dedup.services.group_media_enrichment import resolve_media_image

    url = await resolve_media_image(media_id, variant, poster_cache=getattr(request.app.state, "poster_cache", None))
    if not url:
        return JSONResponse(status_code=404, content=_error_response("dedup.groups.media_image_not_found", "该作品在 TMDB 没有这张图"))
    return RedirectResponse(url, status_code=302)


@router.get("/groups/{group_id}", response_class=JSONResponse, response_model=GetGroupDetailResponse)
async def get_duplicate_group_detail(
    request: Request,
    group_id: str,
    task_id: Optional[str] = Query(None, description="Task ID"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get duplicate group detail with all files and score breakdowns."""
    log_fetch(logger, f"获取重复组详情 - group_id={group_id}")
    normalized_task_id = _normalize_task_id(task_id)
    if task_id is not None and normalized_task_id is None:
        return _groups_invalid_task_id_response()

    try:
        from services.dedup import get_index_service

        group = await get_index_service().get_group_detail(
            normalized_task_id,
            group_id,
            api_prefix=_api_prefix_from_request(request),
        )
    except Exception:
        return _groups_load_failed_response()

    if group is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.groups.not_found", f"重复组 {group_id} 不存在"))
    return _success_response(group)


@router.get("/poster", response_class=FileResponse, response_model=None)
async def get_dedup_poster(
    request: Request,
    path: str = Query(..., description="Local poster path resolved from a .strm file"),
    user: str = Depends(get_admin_user),
) -> Any:
    """Serve a local poster resolved from a ``.strm`` directory."""
    del request, user
    from services.dedup.services.strm_resolver import get_default_strm_resolver

    resolver = get_default_strm_resolver()
    if not resolver.is_allowed_poster_path(path):
        return JSONResponse(status_code=404, content=_error_response("dedup.poster.not_found", "海报不存在"))
    return FileResponse(Path(path))
