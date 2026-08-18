# -*- coding: utf-8 -*-
"""Cloud115 客户端与网关适配。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from core.logging import get_biz_logger_adapter

if TYPE_CHECKING:
    from integrations.cloud115.client import Cloud115Client

    from .integrations.cloud115_ops import Cloud115FileOps

logger = get_biz_logger_adapter(__name__)


def build_cloud115_client(cookie: str) -> Optional["Cloud115Client"]:
    """基于 Cookie 构造真实 Cloud115Client。"""
    try:
        from integrations.cloud115.client import Cloud115Client

        client = Cloud115Client(cookie=cookie)
        logger.ok("✅ 115 客户端初始化成功：已创建 Cloud115Client 实例。无需操作。")
        return client
    except Exception as exc:
        logger.fail(
            "❌ 115 客户端初始化失败：创建 Cloud115Client 实例时发生异常。建议检查 Cookie 是否有效、网络连通性以及日志堆栈。",
            错误=type(exc).__name__,
            exc_info=True,
        )
        return None


class Cloud115Gateway:
    """把真实 Cloud115Client 适配为 dedup 文件操作侧需要的协议。"""

    def __init__(self, client: "Cloud115Client"):
        self._client = client

    async def list_files(
        self,
        cid: int = 0,
        offset: int = 0,
        limit: int = 1000,
    ) -> dict:
        return await self._client.fs_list_folders(cid=cid, offset=offset, limit=limit)

    async def get_storage_info(self) -> dict:
        return await self._client.get_storage_info()

    async def move_files(self, file_ids: list, target_cid: int) -> bool:
        try:
            await self._client.move_files(file_ids, target_cid)
            return True
        except Exception as exc:
            from .integrations.cloud115_ops import is_cloud115_source_not_found

            if is_cloud115_source_not_found(exc):
                raise
            logger.fail(
                "❌ 移动文件失败：调用 115 移动接口时发生异常。建议检查目标目录权限/ID 是否正确以及网络连通性。",
                错误=type(exc).__name__,
                exc_info=True,
            )
            return False

    async def delete_files(self, file_ids: list, to_recycle: bool = True) -> bool:
        try:
            await self._client.delete_files(file_ids, to_recycle=to_recycle)
            return True
        except Exception as exc:
            from .integrations.cloud115_ops import is_cloud115_source_not_found

            if is_cloud115_source_not_found(exc):
                raise
            logger.fail(
                "❌ 删除文件失败：调用 115 删除接口时发生异常。建议检查文件是否仍存在、权限是否足够以及网络连通性。",
                错误=type(exc).__name__,
                exc_info=True,
            )
            return False


Cloud115ClientAdapter = Cloud115Gateway


def build_cloud115_file_ops(client: "Cloud115Client") -> Optional["Cloud115FileOps"]:
    """基于真实 Cloud115Client 构造文件操作对象。"""
    try:
        from .integrations.cloud115_ops import BatchConfig, Cloud115FileOps

        gateway = Cloud115Gateway(client)
        file_ops = Cloud115FileOps(client=gateway, config=BatchConfig())
        logger.ok("✅ 115 文件操作初始化成功：已创建 Cloud115FileOps 实例。无需操作。")
        return file_ops
    except Exception as exc:
        logger.fail(
            "❌ 115 文件操作初始化失败：无法创建 Cloud115FileOps。建议检查 115 客户端是否可用以及依赖模块是否正常导入。",
            错误=type(exc).__name__,
            exc_info=True,
        )
        return None
