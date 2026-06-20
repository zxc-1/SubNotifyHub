# -*- coding: utf-8 -*-
"""Dedup 客户端注册表。

把 client lifecycle / registry 缓存在独立 owner 中，避免 factory 继续承载真实状态。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from core.logging import get_biz_logger_adapter

from . import cloud115_gateway, emby_gateway
from .config_provider import DedupConfigProvider, get_config_provider

if TYPE_CHECKING:
    from integrations.cloud115.client import Cloud115Client

    from .integrations.cloud115_ops import Cloud115FileOps

logger = get_biz_logger_adapter(__name__)


class ClientRegistry:
    """管理 Dedup 运行期客户端单例。"""

    def __init__(self, config_provider: Optional[DedupConfigProvider] = None) -> None:
        self._config_provider = config_provider or get_config_provider()
        self._cloud115_client: Optional["Cloud115Client"] = None
        self._cloud115_ops: Optional["Cloud115FileOps"] = None
        self._emby_ops: Optional[emby_gateway.EmbyGateway] = None

    def reset(self) -> None:
        close_emby = getattr(self._emby_ops, "close_owned_http_client", None)
        if callable(close_emby):
            try:
                close_emby()
            except Exception:
                logger.warn_once(
                    "⚠️ Dedup Emby 客户端重置时关闭自有 HTTP 客户端失败：已继续清理注册表。建议观察连接数或重启服务释放残留连接。",
                    key="dedup.client_registry.close_emby_owned_client_failed",
                    exc_info=True,
                )
        self._cloud115_client = None
        self._cloud115_ops = None
        self._emby_ops = None

    def cloud115_client(self, *, force_new: bool = False):
        if self._cloud115_client is not None and not force_new:
            return self._cloud115_client

        cookie = self._config_provider.get_cloud115_cookie()
        if not cookie:
            logger.warn("⚠️ 115 客户端初始化已跳过：未配置 CLOUD115_COOKIE。建议在设置页面或 .env 配置 115 Cookie 后重启/热重载。")
            self._cloud115_client = None
            if force_new:
                self._cloud115_ops = None
            return None

        client = cloud115_gateway.build_cloud115_client(cookie)
        self._cloud115_client = client
        if force_new:
            self._cloud115_ops = None
        return client

    def cloud115_file_ops(self, *, force_new: bool = False):
        if self._cloud115_ops is not None and not force_new:
            return self._cloud115_ops

        client = self.cloud115_client(force_new=force_new)
        if client is None:
            self._cloud115_ops = None
            return None

        ops = cloud115_gateway.build_cloud115_file_ops(client)
        self._cloud115_ops = ops
        return ops

    def emby_ops(self, *, force_new: bool = False):
        if self._emby_ops is not None and not force_new:
            return self._emby_ops

        base_url, api_key = self._config_provider.get_emby_config()
        if not base_url or not api_key:
            logger.warn("⚠️ Emby 功能已跳过：未配置 EMBY_BASE_URL 或 EMBY_API_KEY。建议在设置页面或 .env 配置后重启/热重载。")
            self._emby_ops = None
            return None

        ops = emby_gateway.build_emby_gateway(base_url, api_key)
        self._emby_ops = ops
        return ops
