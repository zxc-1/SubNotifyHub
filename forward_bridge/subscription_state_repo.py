from __future__ import annotations

import asyncio
from typing import Any

from core.logging import get_biz_logger
from core.task_registry import create_task_logged

from .subscriptions_core import SUB_CACHE, refresh_sub_cache

biz = get_biz_logger(__name__)


class SubscriptionStateRepo:
    """订阅状态读取边界。"""

    async def get_entry(self, tmdb_id: int) -> dict[str, Any] | None:
        tmdb_int = int(tmdb_id)
        entry = SUB_CACHE.get(tmdb_int)
        if entry is not None:
            return entry

        try:
            await asyncio.wait_for(asyncio.shield(refresh_sub_cache()), timeout=0.25)
        except asyncio.TimeoutError:
            pass

        entry = SUB_CACHE.get(tmdb_int)
        if entry is not None:
            return entry

        try:
            create_task_logged(refresh_sub_cache(), name="refresh_sub_cache", log=biz)
        except (RuntimeError, ValueError):
            pass
        return SUB_CACHE.get(tmdb_int)

    async def refresh_entry(self, tmdb_id: int) -> dict[str, Any] | None:
        """强制刷新远端订阅缓存后读取指定条目。"""
        tmdb_int = int(tmdb_id)
        await refresh_sub_cache(force=True)
        return SUB_CACHE.get(tmdb_int)
