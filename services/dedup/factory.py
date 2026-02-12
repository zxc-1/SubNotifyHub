# -*- coding: utf-8 -*-
"""服务工厂模块

负责创建带有真实数据源的服务实例。
将 Cloud115Client、EmbyClient 注入到 MediaScanner 等服务中。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, TYPE_CHECKING

from core.logging import get_biz_logger_adapter

if TYPE_CHECKING:
    from integrations.cloud115.client import Cloud115Client
    from .integrations.cloud115_ops import Cloud115FileOps

logger = get_biz_logger_adapter(__name__)

# 全局客户端实例缓存
_cloud115_client: Optional["Cloud115Client"] = None
_cloud115_ops: Optional["Cloud115FileOps"] = None
_emby_ops: Optional["EmbySpaceOps"] = None


def _get_cloud115_cookie() -> Optional[str]:
    """获取 115 Cookie 配置"""
    try:
        from settings.runtime import get_settings
        s = get_settings()
        cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
        return cookie if cookie else None
    except Exception as e:
        logger.detail("获取 115 Cookie 失败 - 错误=%s", str(e))
        return None


def get_cloud115_client(force_new: bool = False) -> Optional["Cloud115Client"]:
    """获取 Cloud115Client 实例
    
    Args:
        force_new: 是否强制创建新实例
        
    Returns:
        Cloud115Client 实例，无 cookie 配置时返回 None
    """
    global _cloud115_client
    
    if _cloud115_client is not None and not force_new:
        return _cloud115_client
    
    cookie = _get_cloud115_cookie()
    if not cookie:
        logger.warning("115 Cookie 未配置，无法创建 Cloud115Client")
        return None
    
    try:
        from integrations.cloud115.client import Cloud115Client
        _cloud115_client = Cloud115Client(cookie=cookie)
        logger.info("✅ Cloud115Client 初始化成功")
        return _cloud115_client
    except Exception as e:
        logger.error("Cloud115Client 初始化失败 - 错误=%s", str(e))
        return None


def get_cloud115_file_ops(force_new: bool = False) -> Optional["Cloud115FileOps"]:
    """获取 Cloud115FileOps 实例（带真实客户端）
    
    Args:
        force_new: 是否强制创建新实例
        
    Returns:
        Cloud115FileOps 实例
    """
    global _cloud115_ops
    
    if _cloud115_ops is not None and not force_new:
        return _cloud115_ops
    
    client = get_cloud115_client(force_new=force_new)
    if client is None:
        return None
    
    try:
        from .integrations.cloud115_ops import Cloud115FileOps, BatchConfig
        
        # 创建适配器包装 Cloud115Client
        adapter = Cloud115ClientAdapter(client)
        _cloud115_ops = Cloud115FileOps(client=adapter, config=BatchConfig())
        logger.info("✅ Cloud115FileOps 初始化成功")
        return _cloud115_ops
    except Exception as e:
        logger.error("Cloud115FileOps 初始化失败 - 错误=%s", str(e))
        return None


class Cloud115ClientAdapter:
    """Cloud115Client 适配器
    
    将 Cloud115Client 适配为 Cloud115ClientProtocol 接口。
    """
    
    def __init__(self, client: "Cloud115Client"):
        self._client = client
    
    async def list_files(
        self,
        cid: int = 0,
        offset: int = 0,
        limit: int = 1000,
    ) -> dict:
        """列出目录下的文件（包括文件和子目录）"""
        return await self._client.fs_list_folders(cid=cid, offset=offset, limit=limit)
    
    async def get_storage_info(self) -> dict:
        """获取存储信息"""
        return await self._client.get_storage_info()
    
    async def move_files(self, file_ids: list, target_cid: int) -> bool:
        """移动文件到指定目录"""
        try:
            await self._client.move_files(file_ids, target_cid)
            return True
        except Exception as e:
            logger.error("移动文件失败 - 错误=%s", str(e))
            return False
    
    async def delete_files(self, file_ids: list, to_recycle: bool = True) -> bool:
        """删除文件"""
        try:
            await self._client.delete_files(file_ids, to_recycle=to_recycle)
            return True
        except Exception as e:
            logger.error("删除文件失败 - 错误=%s", str(e))
            return False


class EmbySpaceOps:
    """Emby 空间操作适配器
    
    提供 Emby 媒体库统计接口。
    """
    
    def __init__(self, base_url: str, api_key: str):
        """初始化 Emby 适配器
        
        Args:
            base_url: Emby 服务器地址
            api_key: Emby API Key
        """
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._http_client = None
        # 统计总大小需要遍历 Items，代价较高，做一个轻量 TTL 缓存
        self._size_cache_ts: float = 0.0
        self._size_cache_value: int = 0
    
    async def _get_http_client(self):
        """获取 HTTP 客户端"""
        if self._http_client is None:
            try:
                # Prefer the shared client used by other modules (consistent headers/timeout).
                from core.http import get_http_client

                self._http_client = await get_http_client()
            except Exception:
                # Fallback: create a standalone client.
                try:
                    import httpx

                    self._http_client = httpx.AsyncClient(timeout=30.0)
                except ImportError:
                    logger.error("❌ 无法创建 HTTP 客户端")
                    return None
        return self._http_client
    
    async def get_library_stats(self) -> Dict[str, Any]:
        """获取 Emby 媒体库统计
        
        Returns:
            包含 movie_count, series_count, adult_count, total_size 的字典
        """
        http = await self._get_http_client()
        if http is None:
            return self._default_stats()
        
        try:
            # Emby VirtualFolders does not provide ChildCount reliably across versions,
            # so we base counts on /Items/Counts which is stable.
            counts = await self._get_item_counts(http)
            movie_count = int((counts or {}).get("MovieCount", 0) or 0)
            series_count = int((counts or {}).get("SeriesCount", 0) or 0)
            # Optional: attempt to detect "adult" libraries by name. If not detectable, keep 0.
            adult_count = 0
            try:
                libs = await self._get_libraries(http)
                for lib in libs or []:
                    name = str(lib.get("Name") or "").strip()
                    ctype = str(lib.get("CollectionType") or "").lower().strip()
                    if ("成人" in name) or ("adult" in name.lower()) or ctype == "adult":
                        # No stable ChildCount field; best-effort: leave as 0.
                        adult_count = adult_count or 0
            except Exception as e:
                biz.detail("ignored exception in __init__", exc_info=True)
                pass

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
        except Exception as e:
            logger.error("❌ 获取 Emby 统计失败 - 错误=%s", str(e))
            return self._default_stats()

    async def _get_total_size_fast(self, http, max_seconds: float = 5.0) -> tuple[int, str | None]:
        """在严格时间预算内统计 Emby 总大小。

        真实环境里 Emby 库可能很大，逐页累加会被反代/浏览器认为超时，导致前端 JSON 解析失败，UI 保持占位符（--）。
        这里做 TG 同款“稳”：
        - 尽量快速给出结果；
        - 超过预算就返回部分统计 + warning（前端仍然能显示计数）。
        """
        import time

        deadline = time.monotonic() + float(max_seconds or 0)
        total = 0
        start_index = 0
        page_size = 200
        partial = False

        # Prefer cached value if we already have one, but still try to refresh a bit.
        cached = getattr(self, "_size_cache", None)
        if isinstance(cached, int) and cached > 0:
            total = cached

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
                # Use remaining time as timeout so we never block longer than budget.
                resp = await http.get(url, params=params, timeout=max(1.0, float(min(remaining, 5.0))))
                if resp.status_code >= 400:
                    logger.warning("获取 Emby Items 失败 - 状态码=%d", resp.status_code)
                    break

                data = resp.json() or {}
                items = data.get("Items") or []
                if not items:
                    break

                for item in items:
                    try:
                        total += int(item.get("Size") or 0)
                    except Exception as e:
                        biz.detail("ignored exception in __init__", exc_info=True)
                        continue

                if len(items) < page_size:
                    break
                start_index += page_size

            except Exception:
                # Any transient errors: stop size scan but still return counts.
                partial = True
                break

        try:
            setattr(self, "_size_cache", int(total or 0))
        except Exception as e:
            biz.detail("ignored exception in __init__", exc_info=True)
            pass

        if partial:
            return int(total or 0), "Emby 总占用统计较慢：已返回部分统计，可点『刷新』继续累计"
        return int(total or 0), None
    
    async def _get_libraries(self, http) -> list:
        """获取媒体库列表"""
        try:
            url = f"{self._base_url}/Library/VirtualFolders"
            params = {"api_key": self._api_key}
            
            resp = await http.get(url, params=params, timeout=30.0)
            if resp.status_code >= 400:
                logger.warning("获取 Emby 媒体库失败 - 状态码=%d", resp.status_code)
                return []
            
            return resp.json() or []
        except Exception as e:
            logger.error("❌ 获取 Emby 媒体库失败 - 错误=%s", str(e))
            return []
    
    async def _get_item_counts(self, http) -> Dict[str, int]:
        """获取项目计数"""
        try:
            url = f"{self._base_url}/Items/Counts"
            params = {"api_key": self._api_key}
            
            resp = await http.get(url, params=params, timeout=30.0)
            if resp.status_code >= 400:
                logger.warning("获取 Emby 项目计数失败 - 状态码=%d", resp.status_code)
                return {}
            
            return resp.json() or {}
        except Exception as e:
            logger.error("❌ 获取 Emby 项目计数失败 - 错误=%s", str(e))
            return {}

    async def _get_total_size(self, http) -> int:
        """尽可能获取 Emby 媒体库总大小（bytes）。

        Emby 的 /Items/Counts 不包含 size，需遍历 Items 并聚合 MediaSources.Size。
        该操作可能较重，因此上层可做短 TTL 缓存。
        """
        try:
            import time

            now = time.monotonic()
            if self._size_cache_ts and (now - self._size_cache_ts) < 300:
                return int(self._size_cache_value or 0)

            total = 0
            start = 0
            limit = 200
            # Episodes typically dominate; include common video types.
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
                resp = await http.get(url, params=params, timeout=60.0)
                if resp.status_code >= 400:
                    logger.warning("获取 Emby Items 失败 - 状态码=%d", resp.status_code)
                    break
                payload = resp.json() or {}
                items = payload.get("Items") or []
                if not items:
                    break
                for it in items:
                    for ms in (it.get("MediaSources") or []):
                        try:
                            sz = int(ms.get("Size") or 0)
                        except Exception:
                            sz = 0
                        total += sz
                start += len(items)
                total_count = int(payload.get("TotalRecordCount") or 0)
                if total_count and start >= total_count:
                    break
                if len(items) < limit:
                    break
            return int(total)
        except Exception as e:
            logger.error("❌ 统计 Emby 总大小失败 - 错误=%s", str(e))
            return 0

        finally:
            try:
                import time

                self._size_cache_ts = time.monotonic()
                self._size_cache_value = int(total or 0) if 'total' in locals() else int(self._size_cache_value or 0)
            except Exception as e:
                biz.detail("ignored exception in __init__", exc_info=True)
                pass
    
    def _default_stats(self) -> Dict[str, Any]:
        """返回默认统计"""
        return {
            "movie_count": 0,
            "series_count": 0,
            "adult_count": 0,
            "total_size": 0,
        }


def _get_emby_config() -> tuple:
    """获取 Emby 配置
    
    Returns:
        (base_url, api_key) 元组
    """
    try:
        from settings.runtime import get_settings
        s = get_settings()
        base_url = str(getattr(s, "EMBY_BASE_URL", "") or "").strip()
        api_key = str(getattr(s, "EMBY_API_KEY", "") or "").strip()
        return base_url, api_key
    except Exception as e:
        logger.detail("获取 Emby 配置失败 - 错误=%s", str(e))
        return "", ""


def get_emby_ops(force_new: bool = False) -> Optional["EmbySpaceOps"]:
    """获取 EmbySpaceOps 实例
    
    Args:
        force_new: 是否强制创建新实例
        
    Returns:
        EmbySpaceOps 实例，未配置时返回 None
    """
    global _emby_ops
    
    if _emby_ops is not None and not force_new:
        return _emby_ops
    
    base_url, api_key = _get_emby_config()
    if not base_url or not api_key:
        logger.warning("Emby 未配置（EMBY_BASE_URL 或 EMBY_API_KEY 为空）")
        return None
    
    _emby_ops = EmbySpaceOps(base_url, api_key)
    logger.info("✅ EmbySpaceOps 初始化成功 - URL=%s", base_url)
    return _emby_ops




def create_cleaner_with_client() -> "Cleaner":
    """创建带有真实客户端的 Cleaner
    
    Returns:
        Cleaner 实例
    """
    from .services.cleaner import Cleaner
    
    cloud115_ops = get_cloud115_file_ops()
    
    if cloud115_ops:
        logger.info("✅ Cleaner 使用真实 115 客户端")
    else:
        logger.warning("Cleaner 未配置 115 客户端，清理操作将模拟执行")
    
    return Cleaner(cloud115_ops=cloud115_ops)


def reset_clients() -> None:
    """重置所有客户端实例（用于配置更新后刷新）"""
    global _cloud115_client, _cloud115_ops, _emby_ops
    _cloud115_client = None
    _cloud115_ops = None
    _emby_ops = None
    logger.info("✅ 已重置所有客户端实例")
