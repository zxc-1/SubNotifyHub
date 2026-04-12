# -*- coding: utf-8 -*-
"""Dedup 工厂兼容层。

真实 owner 已迁移到 bootstrap / config_provider / gateway / client_registry。
本模块仅保留兼容导出，避免外部调用方一次性断裂。
"""

from __future__ import annotations

from .bootstrap import (
    create_cleaner_with_client,
    get_client_registry,
    get_cloud115_client,
    get_cloud115_file_ops,
    get_emby_ops,
    reset_clients,
)
from .cloud115_gateway import Cloud115Gateway as Cloud115ClientAdapter
from .emby_gateway import EmbyGateway as EmbySpaceOps

__all__ = [
    "create_cleaner_with_client",
    "get_client_registry",
    "get_cloud115_client",
    "get_cloud115_file_ops",
    "get_emby_ops",
    "reset_clients",
    "Cloud115ClientAdapter",
    "EmbySpaceOps",
]
