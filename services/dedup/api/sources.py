# -*- coding: utf-8 -*-
"""Data-source helper endpoints.

Currently used by the dedup scan UI to provide a directory tree browser for 115.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from core.bool_flags import parse_bool_flag
from services.dedup.emby_gateway import EmbyUpstreamError

from ._schemas import (
    GetCloud115DownpathsResponse,
    GetCloud115FoldersResponse,
    GetEmbyLibrariesResponse,
)
from .base import _error_response, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["sources"])


def _bootstrap_module():
    return import_module("services.dedup.bootstrap")


def _pick_name(item: Dict[str, Any]) -> str:
    for k in ("n", "file_name", "name", "fname", "title"):
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return "(未命名)"


def _pick_cid(item: Dict[str, Any]) -> Optional[int]:
    for k in ("cid", "category_id", "folder_id", "id"):
        v = item.get(k)
        try:
            if v is not None and str(v).strip().isdigit():
                return int(v)
        except Exception:
            continue
    return None


def _is_folder(item: Dict[str, Any]) -> bool:
    """Best-effort detect a folder entry from 115 files list response."""
    # directories usually have cid and empty fid; files have fid
    cid = item.get("cid")
    fid = item.get("fid") or item.get("file_id") or item.get("fid")
    if cid is None:
        return False
    if fid in (None, "", 0, "0"):
        return True
    # Some shapes include a flag
    if item.get("is_dir") in (1, "1", True):
        return True
    if item.get("file_type") in (0, "0") and item.get("type") in ("folder", "dir", "directory"):
        return True
    return False


def _normalize_locations(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    locations: List[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        location = item.strip()
        if location:
            locations.append(location)
    return locations


def _cloud115_client_missing_response(bootstrap: Any) -> JSONResponse:
    get_config_provider = getattr(bootstrap, "get_config_provider", lambda: None)
    config_provider = get_config_provider()
    get_cloud115_cookie = getattr(config_provider, "get_cloud115_cookie", lambda: "")
    if str(get_cloud115_cookie() or "").strip():
        return JSONResponse(
            status_code=500,
            content=_error_response("dedup.sources.cloud115_client_failed", "115 客户端初始化失败，请检查 Cookie、依赖和服务日志"),
        )
    # 这是 UI 主动探测配置能力的预期失败，返回业务错误 envelope 即可，避免浏览器把它记录成网络级红错。
    return JSONResponse(
        status_code=200,
        content=_error_response(
            "dedup.sources.cloud115_not_configured",
            "未配置 CLOUD115_COOKIE，请先在设置中配置 115 Cookie 或通过 /115login 扫码登录",
        ),
    )


def _is_cloud115_temporary_error(message: str) -> bool:
    text = message.lower()
    return any(k in message for k in ("开小差", "稍后再试", "风控")) or any(
        k in text for k in ("429", "rate", "waf", "method not allowed", "timeout", "timed out")
    )


@router.get("/sources/115/downpaths", response_class=JSONResponse, response_model=GetCloud115DownpathsResponse)
async def list_115_downpaths(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """List 115 offline download paths (TG同款下拉路径).

    This avoids browsing from cid=0 which is prone to transient '服务器开小差' errors on /files.
    UI should present these as the root entries, then browse inside the chosen cid.
    """
    log_fetch(logger, "115 下载路径浏览：开始获取 115 离线下载路径列表。失败将返回错误提示给前端。")
    try:
        bootstrap = _bootstrap_module()
        client = bootstrap.get_cloud115_client()
        if client is None:
            return _cloud115_client_missing_response(bootstrap)

        items = await client.list_downpath(force_refresh=False)
        if not isinstance(items, list):
            return JSONResponse(
                status_code=502,
                content=_error_response("dedup.sources.cloud115_invalid_response", "115 下载路径响应格式无效"),
            )
        out: List[Dict[str, Any]] = []
        for it in items or []:
            try:
                cid = int(getattr(it, "file_id", 0) or 0)
            except Exception:
                cid = 0
            if cid <= 0:
                return JSONResponse(
                    status_code=502,
                    content=_error_response("dedup.sources.cloud115_invalid_response", "115 下载路径响应格式无效"),
                )
            name = str(getattr(it, "name", "") or "").strip() or str(cid)
            out.append({"cid": cid, "name": name, "selected": parse_bool_flag(getattr(it, "is_selected", False), default=False)})
        return _success_response({"folders": out})
    except Exception as e:
        msg = str(e)
        if _is_cloud115_temporary_error(msg):
            logger.warn("⚠️ 115 下载路径浏览临时失败：远端返回临时错误，将提示前端稍后重试。建议等待片刻或检查 115 是否风控/限流。", 原因=msg[:120])
            return JSONResponse(status_code=503, content=_error_response("dedup.sources.cloud115_temporary", msg))
        logger.fail(
            "❌ 115 下载路径浏览失败：无法获取 115 离线下载路径列表。建议检查 CLOUD115_COOKIE 是否有效以及网络连通性。", 错误=type(e).__name__, exc_info=True
        )
        return JSONResponse(status_code=502, content=_error_response("dedup.sources.cloud115_downpath_failed", msg))


@router.get("/sources/115/folders", response_class=JSONResponse, response_model=GetCloud115FoldersResponse)
async def list_115_folders(
    request: Request,
    cid: int = Query(0, ge=0, description="Parent folder cid (0 for root)"),
    offset: int = Query(0, ge=0, description="Paging offset"),
    limit: int = Query(200, ge=1, le=1000, description="Paging limit"),
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """List folders under a 115 directory.

    Returns folders only (no files) for a directory tree browser UI.
    """
    log_fetch(
        logger, "115 目录浏览：开始列出目录子文件夹（仅文件夹）。失败将提示前端稍后重试。", cid=int(cid or 0), offset=int(offset or 0), limit=int(limit or 200)
    )
    try:
        bootstrap = _bootstrap_module()
        client = bootstrap.get_cloud115_client()
        if client is None:
            return _cloud115_client_missing_response(bootstrap)

        # Use the same parser as tg_bot's directory browser.
        # It has much better compatibility across 115 response shapes.
        folders2, total2 = await client.list_child_folders(
            cid=int(cid or 0),
            offset=int(offset or 0),
            limit=int(limit or 200),
        )
        if not isinstance(folders2, list):
            return JSONResponse(
                status_code=502,
                content=_error_response("dedup.sources.cloud115_invalid_response", "115 目录响应格式无效"),
            )

        folders: List[Dict[str, Any]] = []
        for it in folders2 or []:
            try:
                fc = int(getattr(it, "file_id", 0) or 0)
            except Exception:
                fc = 0
            if fc <= 0:
                return JSONResponse(
                    status_code=502,
                    content=_error_response("dedup.sources.cloud115_invalid_response", "115 目录响应格式无效"),
                )
            name = str(getattr(it, "name", "") or "").strip() or str(fc)
            folders.append({"cid": fc, "name": name})

        # sorting: keep stable
        folders.sort(key=lambda x: str(x.get("name") or ""))

        total: Optional[int]
        try:
            total = int(total2) if total2 is not None else None
        except Exception:
            total = None

        return _success_response(
            {
                "cid": int(cid or 0),
                "offset": int(offset or 0),
                "limit": int(limit or 200),
                "total": total,
                "folders": folders,
            }
        )
    except Exception as e:
        # 115 常见 transient：服务器开小差/风控/429... 这类不需要刷长堆栈吓人，直接把原因返回给 UI。
        msg = str(e)
        if _is_cloud115_temporary_error(msg):
            logger.warn("⚠️ 115 目录浏览临时失败：远端返回临时错误，将提示前端稍后重试。建议等待片刻或检查 115 是否风控/限流。", 原因=str(msg)[:120])
            return JSONResponse(status_code=503, content=_error_response("dedup.sources.cloud115_temporary", msg))
        logger.fail(
            "❌ 115 目录浏览失败：无法列出目录内容（非临时错误）。建议检查 115 接口可用性与 Cookie 权限，并查看错误堆栈。", 错误=type(e).__name__, exc_info=True
        )
        return JSONResponse(status_code=500, content=_error_response("dedup.sources.cloud115_browse_failed", msg))


@router.get("/sources/emby/libraries", response_class=JSONResponse, response_model=GetEmbyLibrariesResponse)
async def list_emby_libraries(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """List Emby libraries (VirtualFolders).

    Used by scan UI to let users choose a library by name (instead of guessing paths).
    """
    log_fetch(logger, "获取 Emby 媒体库列表：开始从 Emby 拉取媒体库信息供 UI 选择。失败将返回错误提示给前端。")
    try:
        bootstrap = _bootstrap_module()
        config_provider = bootstrap.get_config_provider()
        base_url, api_key = config_provider.get_emby_config()
        if not base_url or not api_key:
            return JSONResponse(
                status_code=200,
                content=_error_response("dedup.sources.emby_not_configured", "未配置 EMBY_BASE_URL / EMBY_API_KEY"),
            )

        ops = bootstrap.get_emby_ops()
        if ops is None:
            return JSONResponse(
                status_code=500,
                content=_error_response("dedup.sources.emby_client_failed", "Emby 客户端初始化失败"),
            )

        libs = await ops.list_libraries()
        if not isinstance(libs, list):
            return JSONResponse(
                status_code=502,
                content=_error_response("dedup.sources.emby_invalid_response", "Emby 媒体库响应格式无效"),
            )
        out: List[Dict[str, Any]] = []
        for lib in libs or []:
            if not isinstance(lib, dict):
                return JSONResponse(
                    status_code=502,
                    content=_error_response("dedup.sources.emby_invalid_response", "Emby 媒体库响应格式无效"),
                )
            name = str(lib.get("Name") or "").strip()
            if not name:
                return JSONResponse(
                    status_code=502,
                    content=_error_response("dedup.sources.emby_invalid_response", "Emby 媒体库响应格式无效"),
                )
            out.append(
                {
                    "name": name,
                    "collection_type": str(lib.get("CollectionType") or "").strip(),
                    # Some servers provide ItemId/Id; keep for future use.
                    "item_id": str(lib.get("ItemId") or lib.get("Id") or "").strip() or None,
                    "locations": _normalize_locations(lib.get("Locations")),
                }
            )
        out.sort(key=lambda x: str(x.get("name") or ""))
        return _success_response({"libraries": out})
    except EmbyUpstreamError as e:
        logger.warn("⚠️ 获取 Emby 媒体库失败：Emby 上游返回失败状态，请检查 Emby 服务/API Key。", 状态码=e.status_code)
        return JSONResponse(
            status_code=502,
            content=_error_response("dedup.sources.emby_upstream_failed", str(e)),
        )
    except Exception as e:
        logger.fail(
            "❌ 获取 Emby 媒体库失败：无法从 Emby 获取媒体库列表。建议检查 EMBY_BASE_URL/EMBY_API_KEY 与网络连通性。", 错误=type(e).__name__, exc_info=True
        )
        return JSONResponse(status_code=500, content=_error_response("dedup.sources.emby_libraries_failed", str(e)))
