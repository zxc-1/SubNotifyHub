# -*- coding: utf-8 -*-
"""Dedup 公开 bootstrap seam。"""

from __future__ import annotations

from typing import Optional

from core.logging import get_biz_logger_adapter

from .client_registry import ClientRegistry
from .config_provider import DedupConfigProvider
from .config_provider import get_config_provider as _get_default_config_provider

logger = get_biz_logger_adapter(__name__)

_CLIENT_REGISTRY: Optional[ClientRegistry] = None


def get_client_registry() -> ClientRegistry:
    """返回 Dedup 客户端注册表。"""
    global _CLIENT_REGISTRY
    if _CLIENT_REGISTRY is None:
        _CLIENT_REGISTRY = ClientRegistry(config_provider=_get_default_config_provider())
    return _CLIENT_REGISTRY


def get_config_provider() -> DedupConfigProvider:
    """返回当前注册表正在使用的配置提供器。"""
    return get_client_registry()._config_provider


def get_cloud115_client(force_new: bool = False):
    return get_client_registry().cloud115_client(force_new=force_new)


def get_cloud115_file_ops(force_new: bool = False):
    return get_client_registry().cloud115_file_ops(force_new=force_new)


def get_emby_ops(force_new: bool = False):
    return get_client_registry().emby_ops(force_new=force_new)


def get_cloud115_gateway(force_new: bool = False):
    client = get_cloud115_client(force_new=force_new)
    if client is None:
        return None
    from .cloud115_gateway import Cloud115Gateway

    return Cloud115Gateway(client)


def get_emby_gateway(force_new: bool = False):
    return get_emby_ops(force_new=force_new)


def create_cleaner_with_client():
    """创建带真实客户端的 Cleaner。"""
    from .services.cleaner import Cleaner

    cloud115_ops = get_cloud115_file_ops()
    if cloud115_ops:
        logger.ok("✅ 清理服务已启用真实 115 客户端：后续清理操作将执行真实移动/删除。无需操作。")
    else:
        logger.warn("⚠️ 清理服务未启用真实 115 客户端：非 dry-run 清理将失败关闭。建议配置 CLOUD115_COOKIE 以启用真实清理。")
    return Cleaner(cloud115_ops=cloud115_ops)


def reset_clients() -> None:
    """重置所有客户端实例。"""
    get_client_registry().reset()
    logger.ok("✅ 客户端实例已重置：Cloud115/Emby 客户端缓存已清空。如需在配置变更后立即生效，可触发一次重置。")
