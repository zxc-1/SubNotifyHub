"""Dedup API entrypoint.

Expose media-management APIs under the admin namespace while keeping the
legacy `/api/dedup/*` paths as a compatibility alias.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from core.logging.admin_ops import logger
from services.dedup.api import router as canonical_router


async def _record_legacy_dedup_alias_hit(request: Request) -> None:
    """记录历史 `/api/dedup/*` alias 命中，供退场评估使用。"""
    logger.detail(
        "ℹ️ admin dedup 历史 alias 命中：当前请求仍走 `/api/dedup/*` 兼容入口。",
        事件="admin_dedup_legacy_alias_hit",
        path=request.url.path,
        method=request.method,
    )


router = APIRouter()
# Canonical admin namespace used by the current frontend.
router.include_router(canonical_router, prefix="/admin")
# Backward compatibility for historical callers.
router.include_router(canonical_router, dependencies=[Depends(_record_legacy_dedup_alias_hit)])

__all__ = ["router"]
