from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Tuple

from core.bool_flags import parse_bool_flag
from core.cloud115_urls import cloud115_origin, cloud115_referer, cloud115_webapi_url
from integrations import cloud115_transport
from integrations.cloud115 import client as core


def _cloud115_referer() -> str:
    return cloud115_referer()


def _cloud115_origin() -> str:
    return cloud115_origin()


def _cloud115_files_url() -> str:
    return cloud115_webapi_url("/files")


def _downpath_cache_entry(client: Any) -> tuple[str, float, List[Dict[str, Any]]]:
    now = time.time()
    key = core.cookie_cache_key(client.cookie_str)
    ts, cached = core._DOWNPATH_CACHE.get(key, (0.0, []))
    return key, now, cached


def _downpath_cache_is_valid(now: float, ts: float, cached: List[Dict[str, Any]], *, force_refresh: bool) -> bool:
    return (not force_refresh) and bool(cached) and (now - ts) < core._DOWNPATH_CACHE_TTL_SEC


def _extract_downpath_items(resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    data = resp.get("data")
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data.get("data")  # type: ignore[return-value]
    return []


def _prune_downpath_cache() -> None:
    if len(core._DOWNPATH_CACHE) <= 32:
        return
    try:
        oldest = sorted(core._DOWNPATH_CACHE.items(), key=lambda item: float(item[1][0] or 0.0))
        for key, _value in oldest[: max(1, len(oldest) // 2)]:
            core._DOWNPATH_CACHE.pop(key, None)
    except (ValueError, TypeError, KeyError):
        return


async def get_downpath(client: Any, force_refresh: bool = False) -> List[Dict[str, Any]]:
    key, now, cached = _downpath_cache_entry(client)
    ts, _cached = core._DOWNPATH_CACHE.get(key, (0.0, []))
    if _downpath_cache_is_valid(now, ts, cached, force_refresh=force_refresh):
        return cached

    resp = await cloud115_transport.offline_download_path(client)
    items = _extract_downpath_items(resp)
    core._DOWNPATH_CACHE[key] = (now, items)
    _prune_downpath_cache()
    return items


def _coerce_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (ValueError, TypeError):
        return 0


def _build_downpath_item(raw_item: Dict[str, Any], selected_file_id: int) -> core.Cloud115Item:
    file_id = _coerce_int(raw_item.get("file_id") or raw_item.get("id") or 0)
    name = str(raw_item.get("name") or raw_item.get("file_name") or "")
    is_selected = (file_id == selected_file_id) if selected_file_id else parse_bool_flag(raw_item.get("is_selected", raw_item.get("selected")), default=False)
    return core.Cloud115Item(name=name, file_id=file_id, is_selected=is_selected)


async def list_downpath(client: Any, selected_file_id: int = 0, force_refresh: bool = False) -> List[core.Cloud115Item]:
    items = await get_downpath(client, force_refresh=force_refresh)
    return [_build_downpath_item(item, int(selected_file_id or 0)) for item in items or []]


def _fs_cache_entry(client: Any, cid: int, offset: int, limit: int) -> tuple[tuple[Any, ...], float, Any, float]:
    now = time.time()
    cache_key = (core.cookie_cache_key(client.cookie_str), cid, offset, limit)
    ts, cached = core._FSLIST_CACHE.get(cache_key, (0.0, None))
    return cache_key, ts, cached, now


def _fs_cache_is_valid(now: float, ts: float, cached: Any) -> bool:
    return cached is not None and (now - ts) < float(core._FSLIST_CACHE_TTL_SEC or 0)


def _build_fs_params(cid: int, offset: int, limit: int) -> Dict[str, Any]:
    return {
        "aid": 1,
        "cid": cid,
        "show_dir": 1,
        "format": "json",
        "offset": offset,
        "limit": limit,
        "o": "file_name",
        "asc": 1,
        "natsort": 1,
    }


def _build_fs_headers(client: Any) -> Dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": _cloud115_origin(),
        "Referer": _cloud115_referer(),
        "Cookie": str(client.cookie_str or ""),
    }


def _body_says_method_not_allowed(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    error = str(payload.get("error") or "").strip().lower()
    state = payload.get("state")
    errno = str(payload.get("errno") or "")
    if state not in (0, False, "0", "false", "False"):
        return False
    if "method not allowed" in error or error.startswith("405"):
        return True
    return errno == "980005" and "405" in error


def _json_or_raise(response: Any) -> Dict[str, Any]:
    try:
        payload = response.json()
    except Exception as e:
        text = (getattr(response, "text", "") or "")[:1200]
        if core.looks_like_html(text) or "text/html" in text.lower() or "method not allowed" in text.lower():
            raise RuntimeError(f"115 风控/验证: HTTP {getattr(response, 'status_code', 0)} {text}") from e
        raise RuntimeError(f"115 文件列表返回非 JSON（可能 Cookie 失效或被风控）: {text[:200]}") from e
    if not isinstance(payload, dict):
        raise RuntimeError(f"115 文件列表返回结构异常（非 dict）: {str(payload)[:200]}")
    try:
        return core.check_response(payload)  # type: ignore[misc]
    except Exception:
        return payload


async def _close_response_best_effort(response: Any) -> None:
    close = getattr(response, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception:
        return


async def _request_post_then_get(http: Any, params: Dict[str, Any], headers: Dict[str, str]) -> Any:
    files_url = _cloud115_files_url()
    response = await http.post(files_url, data=params, headers=headers, timeout=30.0)
    if int(response.status_code) == 405:
        await _close_response_best_effort(response)
        response = await http.get(files_url, params=params, headers=headers, timeout=30.0)
    return response


async def _retry_get_on_body_405(http: Any, response: Any, params: Dict[str, Any], headers: Dict[str, str], *, cid: int, offset: int, limit: int) -> Any:
    if int(response.status_code) != 200:
        return response
    try:
        payload = response.json()
    except Exception:
        return response
    if not _body_says_method_not_allowed(payload):
        return response
    core.logger.warn(
        "获取 115 文件列表已降级：接口 body 标识 405(method not allowed)，已自动切换为 GET 重试。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：若频繁出现请降低访问频率（CLOUD115_MIN_INTERVAL_MS）或更新 115 Cookie。",
        cid=cid,
        offset=offset,
        limit=limit,
        errno=str(payload.get("errno")),
        error=str(payload.get("error"))[:120],
    )
    await _close_response_best_effort(response)
    return await http.get(_cloud115_files_url(), params=params, headers=headers, timeout=30.0)


def _ensure_http_ok(response: Any) -> None:
    status_code = int(response.status_code)
    if status_code in (403, 405):
        raise RuntimeError(f"115 风控/验证: HTTP {status_code} {(getattr(response, 'text', '') or '')[:800]}")
    if status_code >= 400:
        raise RuntimeError(f"115 文件列表请求失败: HTTP {status_code}")


async def _retry_post_on_payload_405(
    http: Any,
    payload: Dict[str, Any],
    params: Dict[str, Any],
    headers: Dict[str, str],
    *,
    cid: int,
    offset: int,
    limit: int,
) -> Dict[str, Any]:
    if not _body_says_method_not_allowed(payload):
        return payload
    core.logger.warn(
        "获取 115 文件列表已降级：接口返回 405(method not allowed)，已自动切换为 POST 重试。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：若频繁出现请降低访问频率（CLOUD115_MIN_INTERVAL_MS）或更新 115 Cookie。",
        cid=cid,
        offset=offset,
        limit=limit,
        errno=str(payload.get("errno")),
        error=str(payload.get("error"))[:120],
    )
    second_response = await http.post(_cloud115_files_url(), data=params, headers=headers, timeout=30.0)
    _ensure_http_ok(second_response)
    return _json_or_raise(second_response)


async def _perform_fs_request(client: Any, params: Dict[str, Any], *, cid: int, offset: int, limit: int) -> Dict[str, Any]:
    from core.http import get_http_client

    http = await get_http_client()
    headers = _build_fs_headers(client)
    response = await _request_post_then_get(http, params, headers)
    response = await _retry_get_on_body_405(http, response, params, headers, cid=cid, offset=offset, limit=limit)
    _ensure_http_ok(response)
    payload = _json_or_raise(response)
    if _body_says_method_not_allowed(payload):
        await _close_response_best_effort(response)
    return await _retry_post_on_payload_405(http, payload, params, headers, cid=cid, offset=offset, limit=limit)


def _raise_transient_api_error(payload: Dict[str, Any]) -> None:
    error = payload.get("error")
    state = payload.get("state")
    data = payload.get("data")
    is_bad_state = state in (0, False, "0", "false", "False")
    is_transient_text = isinstance(error, str) and any(keyword in error for keyword in ("开小差", "稍后再试", "繁忙"))
    if is_bad_state or (is_transient_text and data is None):
        raise RuntimeError(f"115 API 返回错误: errno={payload.get('errno')} error={error or state}")


def _log_paging_sample_once(client: Any, payload: Dict[str, Any], *, cid: int, offset: int, limit: int) -> None:
    if getattr(client, "_logged_files_paging", False):
        return
    client._logged_files_paging = True
    paging: Dict[str, Any] = {}
    for key in ("offset", "limit", "page", "page_size", "pageSize", "pagesize", "count", "total", "sys_count", "data_count"):
        if payload.get(key) is not None:
            paging[key] = payload.get(key)
    data = payload.get("data")
    if isinstance(data, dict):
        for key in ("offset", "limit", "page", "page_size", "pageSize", "pagesize", "count", "total"):
            if data.get(key) is not None:
                paging[f"data.{key}"] = data.get(key)
    core.logger.detail("115 文件列表分页样本 - cid=%s offset=%s limit=%s resp=%s", cid, offset, limit, paging)


def _cache_fs_response(cache_key: tuple[Any, ...], payload: Dict[str, Any]) -> None:
    core._FSLIST_CACHE[cache_key] = (time.time(), payload)
    core.prune_fslist_cache(now=time.time())


def _handle_cached_fs_fallback(cached: Any, last_error: Exception | None, *, now: float, ts: float, cid: int, offset: int, limit: int) -> Dict[str, Any]:
    if cached is None or last_error is None or not core._is_retryable_fs_list_error(last_error):
        raise last_error if last_error is not None else core.ExternalServiceError("cloud115 fs_list: unreachable")
    try:
        age = now - float(ts or 0.0)
    except (TypeError, ValueError):
        age = -1.0
    core.logger.warn(
        "获取 115 文件列表临时失败：已回退使用缓存结果以保证目录可浏览。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：若持续出现请更新 115 Cookie 或降低扫描/浏览频率。"
        "（cid=%s offset=%s limit=%s cache_age=%.1fs err=%s）。",
        cid,
        offset,
        limit,
        age,
        last_error,
    )
    return cached  # type: ignore[return-value]


def _raise_final_fs_error(last_error: Exception | None) -> None:
    if last_error is None:
        raise core.ExternalServiceError("cloud115 fs_list: unreachable")
    message = str(last_error)
    if any(keyword in message.lower() for keyword in ("method not allowed", "captcha", "text/html")) or "风控" in message:
        core.raise_115_risk_control(0, message[:200])
    raise last_error


async def fs_list_folders(client: Any, cid: int = 0, *, offset: int = 0, limit: int = 50) -> Dict[str, Any]:
    cid = int(cid or 0)
    offset = int(offset or 0)
    limit = int(limit or 50)
    cache_key, ts, cached, now = _fs_cache_entry(client, cid, offset, limit)
    if _fs_cache_is_valid(now, ts, cached):
        return cached  # type: ignore[return-value]

    params = _build_fs_params(cid, offset, limit)
    backoffs = (0.3, 0.8, 1.6)
    last_error: Exception | None = None

    for attempt in range(int(core._FSLIST_RETRY or 0) + 1):
        await core.cloud115_rate_limit()
        try:
            payload = await _perform_fs_request(client, params, cid=cid, offset=offset, limit=limit)
            _raise_transient_api_error(payload)
            _log_paging_sample_once(client, payload, cid=cid, offset=offset, limit=limit)
            _cache_fs_response(cache_key, payload)
            return payload
        except TimeoutError as e:
            last_error = e
        except Exception as e:
            last_error = e
            if not core._is_retryable_fs_list_error(e):
                raise
        if attempt < int(core._FSLIST_RETRY or 0):
            await asyncio.sleep(backoffs[min(attempt, len(backoffs) - 1)])
            continue
    if cached is not None and last_error is not None:
        return _handle_cached_fs_fallback(cached, last_error, now=now, ts=ts, cid=cid, offset=offset, limit=limit)
    _raise_final_fs_error(last_error)
    raise core.ExternalServiceError("cloud115 fs_list: unreachable")


def _extract_folder_candidates(resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    for key in ("items", "list"):
        value = resp.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

    data = resp.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if not isinstance(data, dict):
        return []

    for key in ("data", "list", "items", "folder", "folders", "dir", "dirs", "sub", "subdirs"):
        value = data.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    for key in ("folder", "folders", "dir", "dirs"):
        value = data.get(key)
        if not isinstance(value, dict):
            continue
        for nested_key in ("data", "list", "items"):
            nested = value.get(nested_key)
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
    return []


def _raise_api_error_shape(resp: Dict[str, Any]) -> None:
    errno = resp.get("errno")
    error = resp.get("error")
    state = resp.get("state")
    if errno is not None and str(errno) not in ("0", "None", ""):
        raise core.ExternalServiceError(f"115 API 返回错误: errno={errno} error={error or state}")
    if state in (False, 0, "0", "false", "False"):
        raise core.ExternalServiceError(f"115 API 返回错误: errno={errno} error={error or state}")


def _log_empty_extract(resp: Dict[str, Any], *, cid: int, offset: int, limit: int) -> None:
    data = resp.get("data")
    brief = {
        "keys": sorted(list(resp.keys()))[:20],
        "errno": resp.get("errno"),
        "error": resp.get("error"),
        "state": resp.get("state"),
        "data_type": type(data).__name__,
        "data_keys": sorted(list(data.keys()))[:20] if isinstance(data, dict) else None,
        "count": resp.get("count") or (data.get("count") if isinstance(data, dict) else None),
        "total": resp.get("total") or (data.get("total") if isinstance(data, dict) else None),
    }
    core.logger.warn(
        "获取 115 子目录列表为空：可能触发风控/接口结构变化，导致无法解析子目录。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：检查 115 Cookie 是否有效，必要时降低频率或更换网络/IP。"
        "（cid=%s offset=%s limit=%s brief=%s）。",
        cid,
        offset,
        limit,
        brief,
    )


def _resolve_total(resp: Dict[str, Any], items: List[Dict[str, Any]]) -> int:
    for key in ("count", "total", "sys_count", "data_count"):
        try:
            if resp.get(key) is not None:
                return int(resp.get(key) or 0)
        except (ValueError, TypeError) as e:
            core.logger.warn_once(
                "115 总数字段解析失败 - field=%s value=%r。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                key,
                resp.get(key),
                exc=e,
            )

    data = resp.get("data")
    if isinstance(data, dict):
        for key in ("count", "total", "sys_count", "data_count"):
            try:
                if data.get(key) is not None:
                    return int(data.get(key) or 0)
            except (ValueError, TypeError) as e:
                core.logger.warn_once(
                    "115 data.* 总数字段解析失败 - field=%s value=%r。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                    key,
                    data.get(key),
                    exc=e,
                )
    return len(items)


def _pick_folder_name(item: Dict[str, Any], fallback_id: int) -> str:
    for key in ("n", "file_name", "name", "fname", "title"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return str(fallback_id)


def _resolve_folder_id(item: Dict[str, Any]) -> int:
    folder_id = _coerce_int(item.get("cid"))
    if folder_id > 0:
        return folder_id
    for key in ("category_id", "folder_id", "dir_id", "file_id", "id"):
        folder_id = _coerce_int(item.get(key))
        if folder_id > 0:
            return folder_id
    return 0


def _is_folder_item(item: Dict[str, Any]) -> bool:
    raw_fid = item.get("fid")
    fid_int = _coerce_int(raw_fid)
    if raw_fid not in (None, "", 0, "0") and fid_int <= 0:
        fid_int = 1
    return fid_int <= 0


def _build_folder_items(items: List[Dict[str, Any]], *, cid: int) -> tuple[List[core.Cloud115Item], List[Dict[str, Any]]]:
    folders: List[core.Cloud115Item] = []
    sample: List[Dict[str, Any]] = []
    for item in items:
        if not _is_folder_item(item):
            continue
        folder_id = _resolve_folder_id(item)
        if folder_id <= 0 or folder_id == cid:
            if folder_id <= 0 and len(sample) < 3:
                sample.append({"keys": list(item.keys())[:20], "cid": item.get("cid"), "fid": item.get("fid"), "name": item.get("n") or item.get("name")})
            continue
        folders.append(core.Cloud115Item(name=_pick_folder_name(item, folder_id), file_id=folder_id, is_selected=False))
    return folders, sample


def _log_empty_folder_filter(items: List[Dict[str, Any]], sample: List[Dict[str, Any]], *, cid: int) -> None:
    if not sample:
        for item in items[:3]:
            sample.append({"keys": list(item.keys())[:20], "cid": item.get("cid"), "fid": item.get("fid"), "name": item.get("n") or item.get("name")})
    core.logger.warn(
        "筛选 115 子目录结果为空：原始列表可能为空或字段结构变化，已无法识别目录项。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：若目录确实有内容，请检查 115 接口返回结构/更新 Cookie/降低频率。"
        "（items=%s cid=%s sample=%s）。",
        len(items),
        cid,
        sample,
    )


async def list_child_folders(client: Any, cid: int = 0, *, offset: int = 0, limit: int = 50) -> Tuple[List[core.Cloud115Item], int]:
    current_cid = int(cid or 0)
    resp = await fs_list_folders(client, current_cid, offset=offset, limit=limit)
    _raise_api_error_shape(resp)
    items = _extract_folder_candidates(resp)
    if not items:
        _log_empty_extract(resp, cid=current_cid, offset=int(offset or 0), limit=int(limit or 0))
    total = _resolve_total(resp, items)
    folders, sample = _build_folder_items(items, cid=current_cid)
    if not folders and items:
        _log_empty_folder_filter(items, sample, cid=current_cid)
    return folders, int(total)
