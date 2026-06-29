from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from douban_hotlist import store as hotlist_store
from douban_hotlist.utils import canonical_list_url, extract_list_key


class HotlistUsecase:
    async def list_subscriptions(self, chat_id: int | None) -> Dict[str, Any]:
        log_fetch("📥 热榜订阅：获取订阅列表")
        try:
            subs = hotlist_store.list_subscriptions(chat_id=chat_id)
        except Exception as e:
            logger.warn_once("热榜订阅：获取订阅列表失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to list subscriptions") from e
        log_ok("✅ 热榜订阅：列表获取完成")
        return {"items": subs}

    async def add_subscription(self, *, chat_id: int, list_url: str, mode: str = "incremental", filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        log_run("▶️ 热榜订阅：新增订阅")
        if not str(list_url or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_url")
        raw = str(list_url or "").strip()
        list_key = extract_list_key(raw) or raw
        normalized_url = canonical_list_url(list_key) or raw
        try:
            hotlist_store.upsert_subscription(chat_id=chat_id, list_key=list_key, list_url=normalized_url, mode=mode, filters=filters)
        except Exception as e:
            logger.warn_once("热榜订阅：新增订阅失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to add subscription") from e
        log_ok("✅ 热榜订阅：新增成功")
        return {"ok": True}

    async def delete_subscription(self, *, chat_id: int, list_key: str) -> Dict[str, Any]:
        log_run("▶️ 热榜订阅：删除订阅")
        if not str(list_key or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            hotlist_store.delete_subscription(chat_id=chat_id, list_key=list_key)
        except Exception as e:
            logger.warn_once("热榜订阅：删除订阅失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to delete subscription") from e
        log_ok("✅ 热榜订阅：删除成功")
        return {"ok": True}

    async def patch_subscription(self, *, chat_id: int, list_key: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        log_run("▶️ 热榜订阅：更新订阅配置")
        if not str(list_key or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            hotlist_store.patch_subscription_filters(chat_id=chat_id, list_key=list_key, patch=patch)
        except Exception as e:
            logger.warn_once("热榜订阅：更新订阅失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to patch subscription") from e
        log_ok("✅ 热榜订阅：更新成功")
        return {"ok": True}

    async def backfill_next(self, *, chat_id: int, list_key: str) -> Dict[str, Any]:
        log_run("▶️ 热榜订阅：触发补抓下一页")
        if not str(list_key or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            # best effort: enqueue next-page backfill
            from douban_hotlist.backfill import backfill_next_page

            await backfill_next_page(chat_id=chat_id, list_key=list_key)
        except Exception as e:
            logger.warn_once("热榜订阅：补抓任务提交失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to backfill next") from e
        log_ok("✅ 热榜订阅：补抓任务已提交")
        return {"ok": True}
