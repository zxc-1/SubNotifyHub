from __future__ import annotations

import asyncio
import copy
from typing import Any

from core.logging import get_biz_logger
from core.task_registry import create_task_logged

from .subscriptions_core import SUB_CACHE, refresh_sub_cache

biz = get_biz_logger(__name__)


def _copy_entry(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    return copy.deepcopy(entry) if entry is not None else None


def _parse_tmdb_id(tmdb_id: int) -> int | None:
    try:
        return int(tmdb_id)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ Forward 订阅状态读取忽略无效 TMDB ID：无法将输入转换为整数。",
            tmdb_id=repr(tmdb_id),
            原因=type(e).__name__,
        )
        return None


class SubscriptionStateRepo:
    """订阅状态读取边界。"""

    async def get_entry(self, tmdb_id: int) -> dict[str, Any] | None:
        tmdb_int = _parse_tmdb_id(tmdb_id)
        if tmdb_int is None:
            return None

        entry = SUB_CACHE.get(tmdb_int)
        if entry is not None:
            return _copy_entry(entry)

        try:
            await asyncio.wait_for(asyncio.shield(refresh_sub_cache()), timeout=0.25)
        except asyncio.TimeoutError:
            pass
        except Exception as e:
            biz.detail(
                "ℹ️ Forward 订阅缓存短刷新失败：已降级为读取当前缓存并安排后台刷新。",
                原因=type(e).__name__,
            )

        entry = SUB_CACHE.get(tmdb_int)
        if entry is not None:
            return _copy_entry(entry)

        try:
            create_task_logged(refresh_sub_cache(), name="refresh_sub_cache", log=biz)
        except (RuntimeError, ValueError):
            pass
        return _copy_entry(SUB_CACHE.get(tmdb_int))

    async def refresh_entry(self, tmdb_id: int) -> dict[str, Any] | None:
        """强制刷新远端订阅缓存后读取指定条目。"""
        tmdb_int = _parse_tmdb_id(tmdb_id)
        if tmdb_int is None:
            return None

        await refresh_sub_cache(force=True)
        return _copy_entry(SUB_CACHE.get(tmdb_int))
