#!/usr/bin/env python3
# encoding: utf-8
from __future__ import annotations

import asyncio
import hashlib
import inspect
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

from core.env_utils import env_float, env_int
from core.exceptions.base import ConfigurationError, ExternalServiceError, ValidationError
from core.logging import get_biz_logger_adapter
from core.loop_local import loop_local

logger = get_biz_logger_adapter(__name__)
log = logger  # 兼容旧代码中使用 log 的地方

# -----------------------------------------------------------------------------
# 115 离线/目录逻辑（SDK 版）
#
# 说明：
# - 旧实现通过 web/lixian + sign/time 来提交离线任务（add_task_url）。
#   近期该流程在部分网络/UA/风控条件下更容易失败，导致 UI 端“测试 Cookie”误判。
# - 现在改为使用 p115client（作为 SDK）封装：
#   - 下拉目录：webapi.115.com/offine/downpath
#   - 磁力离线：lixian.115.com/lixianssp/?ac=add_task_url
#   - 任务列表：lixian.115.com/lixian/?ac=task_lists
# -----------------------------------------------------------------------------

_p115_import_error: Exception | None = None
P115Client: Any | None = None
check_response: Any | None = None

try:
    # p115client 需要 Python >= 3.12
    from p115client import (
        P115Client as _ImportedP115Client,
    )
    from p115client import (
        check_response as _imported_check_response,
    )

    P115Client = _ImportedP115Client
    check_response = _imported_check_response
except Exception as e:  # pragma: no cover
    _p115_import_error = e


@dataclass
class Cloud115Item:
    name: str
    file_id: int
    is_selected: bool = False


@dataclass
class _Cloud115RateLimitState:
    lock: asyncio.Lock
    last_req_ts: float = 0.0


# 目录缓存：避免 UI 端频繁点击“测试/刷新”时触发多次请求
_DOWNPATH_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
# Directory listing cache (folders only). Keeps the dir-browser responsive and reduces
# repeated fs_list calls when users quickly navigate back/forth.
_FSLIST_CACHE: Dict[tuple[str, int, int], Tuple[float, Dict[str, Any]]] = {}
_FSLIST_CACHE_TTL_SEC = env_float("CLOUD115_FSLIST_CACHE_TTL_SEC", 15.0, min_value=0.0, max_value=3600.0)
_FSLIST_RETRY = env_int("CLOUD115_FSLIST_RETRY", 2, min_value=0, max_value=10)  # retries (in addition to first attempt)
_FSLIST_CACHE_MAX = env_int("CLOUD115_FSLIST_CACHE_MAX", 512, min_value=64, max_value=4096)
_DOWNPATH_CACHE_TTL_SEC = 30.0

# 115 风控/限流：机房 IP + 高频目录遍历很容易触发 403/405（返回 HTML 而非 JSON）
# 参考社区实践：遇到 405 视为“需要重新登录/风控”，应当降速 + 退避重试 + 适当熔断。
# 默认把所有 115 WebAPI 调用节流到 ~1.4 rps（可用环境变量调整）。
_CLOUD115_MIN_INTERVAL_MS = env_int("CLOUD115_MIN_INTERVAL_MS", 700, min_value=0, max_value=10000)
_CLOUD115_MAX_RETRY = env_int("CLOUD115_MAX_RETRY", 3, min_value=0, max_value=10)
_CLOUD115_BACKOFF_BASE_MS = env_int("CLOUD115_BACKOFF_BASE_MS", 600, min_value=0, max_value=60000)


def _get_cloud115_rate_limit_state() -> _Cloud115RateLimitState:
    return loop_local(
        "integrations.cloud115.client.rate_limit_state",
        lambda: _Cloud115RateLimitState(lock=asyncio.Lock()),
    )


async def _cloud115_rate_limit() -> None:
    """Loop-local rate limiter for 115 WebAPI calls.

    Asyncio primitives are loop-bound, so the limiter state must not live in a
    module-level singleton.
    """
    interval = max(int(_CLOUD115_MIN_INTERVAL_MS or 0), 0) / 1000.0
    if interval <= 0:
        return
    state = _get_cloud115_rate_limit_state()
    async with state.lock:
        now = time.time()
        wait = (state.last_req_ts + interval) - now
        if wait > 0:
            await asyncio.sleep(wait)
        state.last_req_ts = time.time()


async def cloud115_rate_limit() -> None:
    await _cloud115_rate_limit()


def _looks_like_html(text: str | None) -> bool:
    if not text:
        return False
    t = text.strip().lower()
    return t.startswith("<!doctype") or t.startswith("<html") or ("text/html" in t)


def looks_like_html(text: str | None) -> bool:
    return _looks_like_html(text)


def _raise_115_risk_control(status: int, detail: str = "") -> None:
    # User-friendly message surfaced in UI
    msg = "115 接口触发风控/需要验证（通常是 Cookie 失效、需要人机验证，或请求过于频繁）。"
    if status:
        msg += f" HTTP {status}。"
    if detail:
        msg += f" {detail}"
    msg += " 建议：更新 115 Cookie/CK，降低扫描频率（CLOUD115_MIN_INTERVAL_MS），或更换网络/IP（机房 IP 很容易被限）。"
    raise ExternalServiceError(msg)


def raise_115_risk_control(status: int, detail: str = "") -> None:
    _raise_115_risk_control(status, detail)


def _prune_fslist_cache(now: float | None = None) -> None:
    """Best-effort prune for _FSLIST_CACHE to avoid unbounded growth."""
    global _FSLIST_CACHE

    # Parse now timestamp
    try:
        now_ts = float(now if now is not None else time.time())
    except (ValueError, TypeError):
        now_ts = time.time()

    # Drop expired entries
    try:
        ttl = float(_FSLIST_CACHE_TTL_SEC or 0)
    except (ValueError, TypeError):
        ttl = 0.0

    if ttl > 0:
        for k, (ts, _v) in list(_FSLIST_CACHE.items()):
            try:
                if (now_ts - float(ts or 0.0)) >= ttl:
                    _FSLIST_CACHE.pop(k, None)
            except (ValueError, TypeError, KeyError):
                continue

    # Enforce max size by dropping oldest entries
    try:
        maxn = int(_FSLIST_CACHE_MAX or 0)
    except (ValueError, TypeError):
        maxn = 0

    if maxn > 0 and len(_FSLIST_CACHE) > maxn:
        items = sorted(_FSLIST_CACHE.items(), key=lambda kv: float(kv[1][0] or 0.0))
        drop = max(1, len(items) - maxn)
        for k, _entry in items[:drop]:
            _FSLIST_CACHE.pop(k, None)


def prune_fslist_cache(now: float | None = None) -> None:
    _prune_fslist_cache(now=now)


def _is_retryable_fs_list_error(exc: Exception) -> bool:
    """Whether fs_list should be retried for this exception."""
    # Common transient classes
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)):
        return True

    # Inspect chained causes
    cause = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
    if isinstance(cause, Exception) and cause is not exc:
        if _is_retryable_fs_list_error(cause):
            return True

    name = exc.__class__.__name__.lower()
    if "timeout" in name or "temporar" in name or "connect" in name or "network" in name:
        return True

    # Some SDKs expose status code separately (e.g. HTTPError/ResponseError)
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    try:
        if status is not None and int(status) in (405, 412, 429, 500, 502, 503, 504):
            return True
    except Exception as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：fs_list status_code 解析失败（已忽略） - 原因={type(e).__name__}。建议："
            f"请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    msg = str(exc).lower()
    # 115 / upstream occasionally triggers WAF / 风控，常见为 405 / 412 / 429 或包含 risk-control 文案
    # 115 常见短暂故障文案："服务器开小差"、"稍后再试"
    if any(
        x in msg
        for x in (
            " 405",
            "405 ",
            "method not allowed",
            "waf",
            "risk",
            "风控",
            "412",
            "429",
            "too many",
            "rate limit",
            "server busy",
            "try again",
            "开小差",
            "稍后再试",
        )
    ):
        return True
    keywords = (
        "timeout",
        "timed out",
        "connection reset",
        "reset by peer",
        "broken pipe",
        "server disconnected",
        "remote protocol",
        "eof",
        "connection aborted",
        "connect",
        "handshake",
        "tls",
        "ssl",
        "dns",
        "name or service not known",
        "temporary failure",
        "temporarily unavailable",
        "try again",
    )
    return any(k in msg for k in keywords)


def _cookie_to_str(cookie: Union[str, Dict[str, str], List[Tuple[str, str]], None]) -> str:
    if cookie is None:
        return ""
    if isinstance(cookie, str):
        return _normalize_cookie_str(cookie)
    if isinstance(cookie, dict):
        return _normalize_cookie_str(";".join([f"{k}={v}" for k, v in cookie.items() if k]))
    # list[tuple]
    return _normalize_cookie_str(";".join([f"{k}={v}" for k, v in cookie if k]))


def _normalize_cookie_str(cookie_str: str) -> str:
    """Normalize Cookie header string.

    - Strips whitespace around ';' separators ("; " -> ";")
    - Drops empty segments
    - Preserves order

    Why: some third-party SDK cookie parsers are strict and treat leading spaces
    as part of the cookie name (e.g. " CID"), which breaks auth.
    """
    s = str(cookie_str or "").strip()
    if not s:
        return ""
    parts: list[str] = []
    for seg in s.split(";"):
        seg2 = (seg or "").strip()
        if not seg2:
            continue
        parts.append(seg2)
    return ";".join(parts)


def _cookie_cache_key(cookie_str: str) -> str:
    s = str(cookie_str or "").strip()
    if not s:
        return "empty"
    try:
        return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]
    except (ValueError, TypeError, UnicodeEncodeError):
        return str(abs(hash(s)))


def cookie_cache_key(cookie_str: str) -> str:
    return _cookie_cache_key(cookie_str)


def _create_p115_sdk(cookie_str: str) -> Any:
    if P115Client is None:  # pragma: no cover
        raise ConfigurationError(f"p115client 未安装或导入失败：{_p115_import_error!r}")
    signature = inspect.signature(P115Client)
    if "check_for_relogin" in signature.parameters:
        return P115Client(cookie_str, check_for_relogin=False)
    return P115Client(cookie_str)


class Cloud115Client:
    """115 客户端（SDK 版）

    目前对外保留旧接口名，方便 tg_bot/service.py 与 admin/routes.py 直接复用。
    """

    def __init__(self, cookie: Union[str, Dict[str, str]], timeout: float = 30.0):
        if P115Client is None:  # pragma: no cover
            raise ConfigurationError(f"p115client 未安装或导入失败：{_p115_import_error!r}")

        self.cookie_str = _cookie_to_str(cookie)
        self.timeout = float(timeout)

        # p115client 内部自带请求实现（httpcore），支持 async_ 参数
        # check_for_relogin=False：不在服务端/容器里做交互式登录（由 UI 的扫码登录负责刷新 cookie）
        self._sdk = _create_p115_sdk(self.cookie_str)

        # 115 Web API 的分页字段在不同版本/端可能有差异；仅在首次 files 列表请求时打印一次样本便于排障。
        self._logged_files_paging = False

    async def _await_with_timeout(self, coro: asyncio.Future[Any] | asyncio.Task[Any] | Any, *, action: str) -> Any:
        from integrations import cloud115_transport

        return await cloud115_transport.await_with_timeout(self, coro, action=action)

    async def close(self) -> None:
        # p115client 不需要显式 close（内部请求按次创建/复用），这里保留方法以兼容旧调用
        return None

    # ----------------------------- DownPath -----------------------------

    async def get_downpath(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        from integrations import cloud115_fs_flow

        return await cloud115_fs_flow.get_downpath(self, force_refresh=force_refresh)

    async def list_downpath(self, selected_file_id: int = 0, force_refresh: bool = False) -> List[Cloud115Item]:
        from integrations import cloud115_fs_flow

        return await cloud115_fs_flow.list_downpath(self, selected_file_id=selected_file_id, force_refresh=force_refresh)

    # ----------------------------- Magnet Offline -----------------------------

    async def add_offline_url(self, url: str, wp_path_id: Optional[int] = None) -> Dict[str, Any]:
        """提交 115 离线任务（SDK 版）。

        115 的 SDK 离线 URL 提交接口支持多种 URL 类型（transport 层兼容
        `offline_add_url` 与新版 `clouddownload_task_add_url` 方法），例如：
          - magnet:?xt=urn:btih:...
          - ed2k://...
          - http(s)://...
          - ftp://...

        - url: 任意支持类型的下载链接
        - wp_path_id: 目标目录 id（为空则走 115 默认目录）
        """
        url = (url or "").strip()
        if not url:
            raise ValidationError("url 不能为空")

        payload: Dict[str, Any] = {"url": url}
        if wp_path_id:
            payload["wp_path_id"] = int(wp_path_id)

        # lixianssp: POST https://lixian.115.com/lixianssp/?ac=add_task_url
        # 具体 SDK 方法名由 cloud115_transport.offline_add_url 选择，保持 payload 字段原样透传。
        from integrations import cloud115_transport

        return await cloud115_transport.offline_add_url(self, payload)

    # -----------------------------------------------------------------
    # Backward-compatible aliases (older tg_bot implementations)
    # -----------------------------------------------------------------

    async def offline_add_task(self, url: str, wp_path_id: Optional[int] = None) -> Dict[str, Any]:
        """Alias for add_offline_url (kept for compatibility)."""
        return await self.add_offline_url(url, wp_path_id=wp_path_id)

    async def add_magnet_task(self, magnet: str, wp_path_id: Optional[int] = None) -> Dict[str, Any]:
        """提交磁力离线任务（SDK 版）

        - magnet: magnet:?xt=urn:btih:...
        - wp_path_id: 目标目录 id（为空则走 115 默认目录）
        """
        magnet = (magnet or "").strip()
        if not magnet.startswith("magnet:"):
            raise ValidationError("magnet 链接不合法")
        return await self.add_offline_url(magnet, wp_path_id=wp_path_id)

    async def fetch_task_list(self, page: int = 1) -> Dict[str, Any]:
        """获取离线任务列表（用于提交后轮询确认）。

        仍然返回 115 原始结构（一般包含 tasks 列表），调用方自己解析。
        """
        page = int(page or 1)
        from integrations import cloud115_transport

        return await cloud115_transport.offline_list(self, page)

    # ----------------------------- FS Browse -----------------------------

    async def fs_list_folders(self, cid: int = 0, *, offset: int = 0, limit: int = 50) -> Dict[str, Any]:
        from integrations import cloud115_fs_flow

        return await cloud115_fs_flow.fs_list_folders(self, cid=cid, offset=offset, limit=limit)

    async def list_child_folders(self, cid: int = 0, *, offset: int = 0, limit: int = 50) -> Tuple[List[Cloud115Item], int]:
        from integrations import cloud115_fs_flow

        return await cloud115_fs_flow.list_child_folders(self, cid=cid, offset=offset, limit=limit)

    async def get_storage_info(self) -> Dict[str, Any]:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.get_storage_info(self)

    async def get_offline_space(self) -> Dict[str, Any]:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.get_offline_space(self)

    async def get_quota_package_info(self) -> Dict[str, Any]:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.get_quota_package_info(self)

    # ----------------------------- File Operations -----------------------------

    async def move_files(self, file_ids: List[Union[str, int]], target_cid: int) -> Dict[str, Any]:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.move_files(self, file_ids, target_cid)

    async def delete_files(
        self,
        file_ids: List[Union[str, int]],
        to_recycle: bool = True,
    ) -> Dict[str, Any]:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.delete_files(self, file_ids, to_recycle=to_recycle)

    async def move_file(self, file_id: Union[str, int], target_cid: int) -> bool:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.move_file(self, file_id, target_cid)

    async def delete_file(self, file_id: Union[str, int], to_recycle: bool = True) -> bool:
        from integrations import cloud115_file_ops

        return await cloud115_file_ops.delete_file(self, file_id, to_recycle=to_recycle)
