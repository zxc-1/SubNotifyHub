from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from core.logging.admin_ops import logger, log_fetch, log_ok, log_run

from douban_hotlist import store as hotlist_store


class HotlistUsecase:
    async def list_subscriptions(self, chat_id: int | None) -> Dict[str, Any]:
        log_fetch("hotlist.list")
        try:
            subs = hotlist_store.list_subscriptions(chat_id=chat_id)
        except Exception as e:
            logger.detail("hotlist list failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to list subscriptions") from e
        log_ok("hotlist.list")
        return {"items": subs}

    async def add_subscription(self, *, chat_id: int, list_url: str, mode: str = "incremental", filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        log_run("hotlist.add")
        if not list_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_url")
        try:
            hotlist_store.upsert_subscription(chat_id=chat_id, list_key=list_url, list_url=list_url, mode=mode, filters=filters)
        except Exception as e:
            logger.detail("hotlist add failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to add subscription") from e
        log_ok("hotlist.add")
        return {"ok": True}

    async def delete_subscription(self, *, chat_id: int, list_key: str) -> Dict[str, Any]:
        log_run("hotlist.delete")
        if not list_key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            hotlist_store.delete_subscription(chat_id=chat_id, list_key=list_key)
        except Exception as e:
            logger.detail("hotlist delete failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to delete subscription") from e
        log_ok("hotlist.delete")
        return {"ok": True}

    async def patch_subscription(self, *, chat_id: int, list_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        log_run("hotlist.patch")
        if not list_key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            hotlist_store.patch_subscription(chat_id=chat_id, list_key=list_key, patch=patch)
        except Exception as e:
            logger.detail("hotlist patch failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to patch subscription") from e
        log_ok("hotlist.patch")
        return {"ok": True}

    async def backfill_next(self, *, chat_id: int, list_key: str) -> Dict[str, Any]:
        log_run("hotlist.backfill_next")
        if not list_key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            # best effort: enqueue next-page backfill
            from douban_hotlist.backfill import backfill_next_page
            await backfill_next_page(chat_id=chat_id, list_key=list_key)
        except Exception as e:
            logger.detail("hotlist backfill_next failed", exc_info=True)
            raise HTTPException(status_code=500, detail="failed to backfill next") from e
        log_ok("hotlist.backfill_next")
        return {"ok": True}
