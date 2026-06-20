# -*- coding: utf-8 -*-
"""Emby 网关适配。"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


class EmbyGatewayError(RuntimeError):
    """Raised when an Emby gateway operation cannot return trustworthy data."""


class EmbyUpstreamError(EmbyGatewayError):
    """Raised when Emby responds but rejects or fails the upstream request."""

    def __init__(self, status_code: int):
        self.status_code = int(status_code)
        super().__init__(f"Emby library request failed with HTTP {self.status_code}")


class EmbyGateway:
    """Emby 空间操作适配器。"""

    def __init__(self, base_url: str, api_key: str):
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._http_client = None
        self._owns_http_client = False
        self._size_cache_ts: float = 0.0
        self._size_cache_value: int = 0

    def _cached_http_client_closed(self) -> bool:
        client = self._http_client
        if client is None:
            return False
        for attr in ("is_closed", "closed"):
            try:
                value = getattr(client, attr)
            except Exception:
                continue
            if bool(value):
                return True
        return False

    async def _get_http_client(self):
        if self._cached_http_client_closed():
            self._http_client = None
            self._owns_http_client = False
        if self._http_client is None:
            try:
                from core.http import get_http_client

                self._http_client = await get_http_client()
                self._owns_http_client = False
            except Exception:
                try:
                    import httpx

                    self._http_client = httpx.AsyncClient(timeout=30.0)
                    self._owns_http_client = True
                except ImportError:
                    logger.fail("❌ HTTP 客户端创建失败：无法进行 Emby API 调用。建议检查网络库依赖与运行时环境。")
                    return None
        return self._http_client

    async def _aclose_owned_http_client(self, http_client) -> None:
        try:
            await http_client.aclose()
        except Exception as exc:
            logger.warn("⚠️ 关闭 Emby fallback HTTP 客户端失败：已忽略并继续重置流程。", 错误=type(exc).__name__, exc_info=True)

    def close_owned_http_client(self) -> None:
        http_client = self._http_client
        owns_http_client = self._owns_http_client
        self._http_client = None
        self._owns_http_client = False

        if http_client is None or not owns_http_client:
            return

        close_coro = self._aclose_owned_http_client(http_client)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(close_coro)
            return

        loop.create_task(close_coro)

    async def get_library_stats(self) -> Dict[str, Any]:
        http = await self._get_http_client()
        if http is None:
            return self._default_stats()

        try:
            counts = await self._get_item_counts(http)
            movie_count = int((counts or {}).get("MovieCount", 0) or 0)
            series_count = int((counts or {}).get("SeriesCount", 0) or 0)
            adult_count = 0
            try:
                libraries = await self._get_libraries(http)
                for library in libraries or []:
                    name = str(library.get("Name") or "").strip()
                    collection_type = str(library.get("CollectionType") or "").lower().strip()
                    if ("成人" in name) or ("adult" in name.lower()) or collection_type == "adult":
                        adult_count += 1
            except Exception:
                logger.warn_once(
                    "⚠️ 已忽略异常并继续执行：__init__ 内部发生异常，已降级继续（不影响主流程）。",
                    key="ignored:__init__",
                    site="__init__",
                    exc_info=True,
                )

            total_size, size_warn = await self._get_total_size_fast(http)
            payload = {
                "movie_count": movie_count,
                "series_count": series_count,
                "adult_count": int(adult_count or 0),
                "total_size": int(total_size or 0),
            }
            if size_warn:
                payload["warning"] = str(size_warn)
            return payload
        except Exception as exc:
            logger.fail(
                "❌ 获取 Emby 统计失败：请求 Emby API 时发生异常。建议检查 EMBY_BASE_URL/EMBY_API_KEY 以及网络连通性。",
                错误=type(exc).__name__,
                exc_info=True,
            )
            return self._default_stats()

    async def _get_total_size_fast(self, http, max_seconds: float = 5.0) -> tuple[int, str | None]:  # noqa: C901  # modularity: ignore
        import time

        now = time.monotonic()
        if self._size_cache_ts and (now - self._size_cache_ts) < 300:
            return int(self._size_cache_value or 0), None

        deadline = time.monotonic() + float(max_seconds or 0)
        total = 0
        start_index = 0
        page_size = 200
        partial = False

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                partial = True
                break

            try:
                url = f"{self._base_url}/Items"
                params = {
                    "api_key": self._api_key,
                    "Recursive": True,
                    "IncludeItemTypes": "Movie,Series,Episode",
                    "Fields": "Size",
                    "StartIndex": start_index,
                    "Limit": page_size,
                }
                response = await http.get(url, params=params, timeout=max(1.0, float(min(remaining, 5.0))))
                if response.status_code >= 400:
                    logger.warn("⚠️ 获取 Emby Items 失败：Emby 返回非 2xx 状态码。建议检查 Emby 服务状态与 API Key 权限。", 状态码=int(response.status_code))
                    break

                data = response.json() or {}
                if not isinstance(data, dict):
                    logger.warn("⚠️ 获取 Emby 总占用失败：Emby Items 返回 JSON 不是对象，已停止统计并返回当前结果。建议检查 /Items 响应格式。")
                    break
                items = data.get("Items") or []
                if not isinstance(items, list):
                    logger.warn("⚠️ 获取 Emby 总占用失败：Emby Items 字段不是列表，已停止统计并返回当前结果。建议检查 /Items 响应格式。")
                    break
                if not items:
                    break

                for item in items:
                    try:
                        total += int(item.get("Size") or 0)
                    except Exception:
                        logger.warn_once(
                            "⚠️ 已忽略异常并继续执行：__init__ 内部发生异常，已降级继续（不影响主流程）。",
                            key="ignored:__init__",
                            site="__init__",
                            exc_info=True,
                        )
                        continue

                if len(items) < page_size:
                    break
                start_index += page_size
            except Exception:
                partial = True
                break

        if partial:
            return int(total or 0), "Emby 总占用统计较慢：已返回部分统计，可稍后点『刷新』重试"
        try:
            self._size_cache_ts = time.monotonic()
            self._size_cache_value = int(total or 0)
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：__init__ 内部发生异常，已降级继续（不影响主流程）。",
                key="ignored:__init__",
                site="__init__",
                exc_info=True,
            )
        return int(total or 0), None

    async def list_libraries(self) -> list:
        """获取 Emby 媒体库列表（公开方法）

        Returns:
            媒体库列表，每项包含 Name, CollectionType 等字段
        """
        http = await self._get_http_client()
        if http is None:
            raise EmbyGatewayError("Emby HTTP client is unavailable")
        return await self._get_libraries(http)

    async def _get_libraries(self, http) -> list:
        try:
            url = f"{self._base_url}/Library/VirtualFolders"
            params = {"api_key": self._api_key}
            response = await http.get(url, params=params, timeout=30.0)
            if response.status_code >= 400:
                logger.warn("⚠️ 获取 Emby 媒体库失败：Emby 返回非 2xx 状态码。建议检查 Emby 服务状态与 API Key 权限。", 状态码=int(response.status_code))
                raise EmbyUpstreamError(int(response.status_code))
            payload = response.json() or []
            if not isinstance(payload, list):
                logger.warn("⚠️ 获取 Emby 媒体库失败：Emby 返回 JSON 不是列表，已降级为空媒体库。建议检查 /Library/VirtualFolders 响应格式。")
                return []
            return payload
        except Exception as exc:
            logger.fail(
                "❌ 获取 Emby 媒体库失败：请求 Emby API 时发生异常。建议检查 EMBY_BASE_URL/EMBY_API_KEY 以及网络连通性。",
                错误=type(exc).__name__,
                exc_info=True,
            )
            raise

    async def _get_item_counts(self, http) -> Dict[str, int]:
        try:
            url = f"{self._base_url}/Items/Counts"
            params = {"api_key": self._api_key}
            response = await http.get(url, params=params, timeout=30.0)
            if response.status_code >= 400:
                logger.warn("⚠️ 获取 Emby 项目计数失败：Emby 返回非 2xx 状态码。建议检查 Emby 服务状态与 API Key 权限。", 状态码=int(response.status_code))
                return {}
            payload = response.json() or {}
            if not isinstance(payload, dict):
                logger.warn("⚠️ 获取 Emby 项目计数失败：Emby 返回 JSON 不是对象，已降级为空统计。建议检查 Emby /Items/Counts 响应格式。")
                return {}
            return payload
        except Exception as exc:
            logger.fail("❌ 获取 Emby 项目计数失败：请求 Emby API 时发生异常。建议检查 Emby 服务状态/网络/限流。", 错误=type(exc).__name__, exc_info=True)
            return {}

    async def _get_total_size(self, http) -> int:  # noqa: C901  # modularity: ignore
        total = 0
        try:
            import time

            now = time.monotonic()
            if self._size_cache_ts and (now - self._size_cache_ts) < 300:
                return int(self._size_cache_value or 0)

            start = 0
            limit = 200
            include_types = "Movie,Episode,Video"
            while True:
                url = f"{self._base_url}/Items"
                params = {
                    "api_key": self._api_key,
                    "Recursive": "true",
                    "IncludeItemTypes": include_types,
                    "Fields": "MediaSources",
                    "StartIndex": start,
                    "Limit": limit,
                }
                response = await http.get(url, params=params, timeout=60.0)
                if response.status_code >= 400:
                    logger.warn("⚠️ 获取 Emby Items 失败：Emby 返回非 2xx 状态码。建议检查 Emby 服务状态与 API Key 权限。", 状态码=int(response.status_code))
                    break
                payload = response.json() or {}
                if not isinstance(payload, dict):
                    logger.warn("⚠️ 统计 Emby 总大小失败：Emby Items 返回 JSON 不是对象，已停止统计并返回当前结果。建议检查 /Items 响应格式。")
                    break
                items = payload.get("Items") or []
                if not isinstance(items, list):
                    logger.warn("⚠️ 统计 Emby 总大小失败：Emby Items 字段不是列表，已停止统计并返回当前结果。建议检查 /Items 响应格式。")
                    break
                if not items:
                    break
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    media_sources = item.get("MediaSources") or []
                    if isinstance(media_sources, dict):
                        media_sources = [media_sources]
                    if not isinstance(media_sources, list):
                        continue
                    for media_source in media_sources:
                        if not isinstance(media_source, dict):
                            continue
                        try:
                            total += int(media_source.get("Size") or 0)
                        except Exception:
                            continue
                start += len(items)
                try:
                    total_count = int(payload.get("TotalRecordCount") or 0)
                except (TypeError, ValueError):
                    total_count = 0
                if total_count and start >= total_count:
                    break
                if len(items) < limit:
                    break
            return int(total)
        except Exception as exc:
            logger.fail("❌ 统计 Emby 总大小失败：请求 Emby API 时发生异常。建议检查 Emby 服务状态与网络连通性。", 错误=type(exc).__name__, exc_info=True)
            return 0
        finally:
            try:
                import time

                self._size_cache_ts = time.monotonic()
                self._size_cache_value = int(total or 0)
            except Exception:
                logger.warn_once(
                    "⚠️ 已忽略异常并继续执行：__init__ 内部发生异常，已降级继续（不影响主流程）。",
                    key="ignored:__init__",
                    site="__init__",
                    exc_info=True,
                )

    def _default_stats(self) -> Dict[str, Any]:
        return {
            "movie_count": 0,
            "series_count": 0,
            "adult_count": 0,
            "total_size": 0,
        }


EmbySpaceOps = EmbyGateway


def build_emby_gateway(base_url: str, api_key: str) -> EmbyGateway:
    """构造 Emby 网关。"""
    gateway = EmbyGateway(base_url, api_key)
    logger.ok("✅ Emby 客户端初始化成功：已创建 EmbySpaceOps 实例。无需操作。", 地址=str(base_url))
    return gateway
