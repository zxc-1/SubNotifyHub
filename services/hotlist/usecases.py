from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from douban_hotlist import store as hotlist_store
from douban_hotlist.config_state import public_subscription
from douban_hotlist.config_validation import validate_user_filters
from douban_hotlist.utils import canonical_list_url, extract_list_key

# douban_hotlist/backfill_flow.run_backfill_next_page 的失败原因 → HTTP 状态与给页面看的说明
_BACKFILL_FAILURES: Dict[str, tuple[int, str]] = {
    "SUB_NOT_FOUND": (status.HTTP_404_NOT_FOUND, "订阅不存在，可能已被删除"),
    "AUTO_CREATE_GLOBAL_OFF": (status.HTTP_409_CONFLICT, "全局已关闭自动建订阅（HOTLIST_AUTO_CREATE_SUBS=false），补抓不会建订阅，也不会推进页码"),
    "FETCH_FAILED": (status.HTTP_502_BAD_GATEWAY, "抓取榜单失败，请稍后重试"),
    "PENDING_CAPACITY": (409, "待重试队列已满，游标未推进，请稍后重试"),
    "STATE_WRITE_FAILED": (503, "重试状态保存失败，游标未推进"),
    "SEEN_WRITE_FAILED": (503, "已见状态保存失败，游标未推进"),
    "CURSOR_CHANGED": (409, "补抓进度已变化，请刷新后重试"),
    "SUBSCRIPTION_CHANGED": (409, "订阅配置已变化，请刷新后重试"),
}

# 新订阅的首轮状态，与 TG（tg_bot/features/hotlist/commands.py）一致：只追订阅之后上榜的，先做基线
_FIRST_ROUND_FILTERS: Dict[str, Any] = {
    "sub_policy": "new_only",
    "page_size": 20,
    "baseline_pages": 1,
    "backfill_cursor": 0,
    "baseline_ready": False,
    "baseline_attempts": 0,
}
INCLUDE_CURRENT_MAX = 50


def clamp_include_current(raw: Any) -> int:
    """新订阅时「同时处理当前榜单前 N 名」的 N：非法值按 0（不处理），上限 INCLUDE_CURRENT_MAX。"""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, min(INCLUDE_CURRENT_MAX, value))


class HotlistUsecase:
    async def list_subscriptions(self, chat_id: int | None) -> Dict[str, Any]:
        log_fetch("📥 热榜订阅：获取订阅列表")
        try:
            subs = hotlist_store.list_subscriptions(chat_id=chat_id)
        except Exception as e:
            logger.warn_once("热榜订阅：获取订阅列表失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to list subscriptions") from e
        log_ok("✅ 热榜订阅：列表获取完成")
        return {"items": [public_subscription(sub) for sub in subs]}

    async def add_subscription(
        self,
        *,
        chat_id: int,
        list_url: str,
        mode: str = "incremental",
        filters: Optional[Dict[str, Any]] = None,
        include_current: int = 0,
    ) -> Dict[str, Any]:
        """新建订阅：只追之后上榜的（先做基线）；include_current>0 时再按订阅规则处理当前前 N 名。已订阅则原样保留，不覆盖进度和规则。"""
        log_run("▶️ 热榜订阅：新增订阅")
        if not str(list_url or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_url")
        raw = str(list_url or "").strip()
        list_key = extract_list_key(raw) or raw
        normalized_url = canonical_list_url(list_key) or raw
        try:
            validated = validate_user_filters(filters or {})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            if hotlist_store.get_subscription(chat_id=chat_id, list_key=list_key):
                log_ok("✅ 热榜订阅：已订阅过，保留原有进度和规则")
                return {"already_subscribed": True, "list_key": list_key}
            created = hotlist_store.create_subscription(
                chat_id=chat_id,
                list_key=list_key,
                list_url=normalized_url,
                mode=mode,
                filters=validated,
                system_filters=_FIRST_ROUND_FILTERS,
            )
            if not created:
                return {"already_subscribed": True, "list_key": list_key}
        except Exception as e:
            logger.warn_once("热榜订阅：新增订阅失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to add subscription") from e
        count = clamp_include_current(include_current)
        result: Dict[str, Any] = {"already_subscribed": False, "list_key": list_key}
        if count:
            result["include_current"] = await _run_first_round_with_current(chat_id=chat_id, list_key=list_key, count=count)
        else:
            _schedule_baseline(chat_id=chat_id, list_key=list_key)
        log_ok("✅ 热榜订阅：新增成功")
        return result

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

    async def patch_subscription(
        self, *, chat_id: int, list_key: str, patch: Dict[str, Any], expected_version: int | None = None, expected_generation: str | None = None
    ) -> Dict[str, Any]:
        """写回订阅配置。暂停 → 恢复时，暂停期间上榜、还没建订阅的条目可能排在补抓游标前面，游标回到第 1 名。"""
        log_run("▶️ 热榜订阅：更新订阅配置")
        if not str(list_key or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        was_paused = _paused_before_patch(chat_id=chat_id, list_key=list_key)
        try:
            version = hotlist_store.patch_subscription_filters(
                chat_id=chat_id, list_key=list_key, patch=patch, expected_version=expected_version, expected_generation=expected_generation
            )
        except hotlist_store.SubscriptionNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except hotlist_store.SubscriptionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as e:
            logger.warn_once("热榜订阅：更新订阅失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to patch subscription") from e
        result: Dict[str, Any] = {"ok": True, "rules_version": version, **_rewind_if_resumed(chat_id=chat_id, list_key=list_key, was_paused=was_paused)}
        log_ok("✅ 热榜订阅：更新成功")
        return result

    async def backfill_next(self, *, chat_id: int, list_key: str) -> Dict[str, Any]:
        """补抓下一页：同步执行完再返回这一页的范围与新建 / 失败 / 跳过数；失败按原因返回 4xx / 5xx。"""
        log_run("▶️ 热榜订阅：触发补抓下一页")
        if not str(list_key or "").strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing list_key")
        try:
            from douban_hotlist.backfill import backfill_next_page

            result = dict(await backfill_next_page(chat_id=chat_id, list_key=list_key) or {})
        except Exception as e:
            logger.warn_once("热榜订阅：补抓下一页执行失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            raise HTTPException(status_code=500, detail="failed to backfill next") from e
        if not result.get("ok"):
            reason = str(result.get("reason") or "UNKNOWN")
            code, detail = _BACKFILL_FAILURES.get(reason.upper(), (status.HTTP_500_INTERNAL_SERVER_ERROR, f"补抓失败（{reason}）"))
            raise HTTPException(status_code=code, detail=detail)
        log_ok("✅ 热榜订阅：补抓下一页完成")
        return {key: value for key, value in result.items() if key != "ok"}


def _schedule_baseline(*, chat_id: int, list_key: str) -> None:
    try:
        from core.task_registry import create_task_logged
        from douban_hotlist.backfill import init_baseline_after_subscribe

        create_task_logged(init_baseline_after_subscribe(chat_id=chat_id, list_key=list_key), name="hotlist_baseline")
    except (ImportError, RuntimeError) as e:
        # 订阅已建好；基线没排上时下一轮轮询会自己补做（baseline_ready=False 的订阅先记已见、不建订阅）
        logger.warn_once("热榜订阅：基线任务没能排上，已回退为由下一轮轮询补做基线。建议：查看日志里的原因；不影响订阅本身。", exc=e)


def _paused_before_patch(*, chat_id: int, list_key: str) -> bool:
    try:
        from douban_hotlist.backfill import is_subscription_paused

        return is_subscription_paused(chat_id=chat_id, list_key=list_key)
    except (sqlite3.Error, OSError, TypeError, ValueError) as e:
        logger.warn_once("热榜订阅：读取暂停状态失败，这次恢复不会回退补抓游标。建议：查看日志里的原因；不影响本次修改。", exc=e)
        return False


def _rewind_if_resumed(*, chat_id: int, list_key: str, was_paused: bool) -> Dict[str, Any]:
    """只在「改之前暂停、改之后没暂停」时回退游标；见 douban_hotlist/backfill_flow.rewind_backfill_after_resume。"""
    if not was_paused:
        return {"backfill_reset": False}
    try:
        from douban_hotlist.backfill import is_subscription_paused, rewind_after_resume

        if is_subscription_paused(chat_id=chat_id, list_key=list_key):
            return {"backfill_reset": False}
        return dict(rewind_after_resume(chat_id=chat_id, list_key=list_key) or {"backfill_reset": False})
    except (sqlite3.Error, OSError, TypeError, ValueError) as e:
        logger.warn_once("热榜订阅：订阅已恢复，但回退补抓游标失败。建议：查看日志里的原因后再暂停、恢复一次。", exc=e)
        return {"backfill_reset": False}


async def _run_first_round_with_current(*, chat_id: int, list_key: str, count: int) -> Dict[str, Any]:
    """先做基线（订阅时的榜单都记为已见），再按订阅规则处理当前前 count 名；和 TG「订阅（包含当前）」同一条路径。"""
    from douban_hotlist.backfill import first_round_with_current

    try:
        result = dict(await first_round_with_current(chat_id=chat_id, list_key=list_key, count=count) or {})
    except Exception as e:
        logger.warn_once("热榜订阅：处理当前前 N 名失败，订阅已建好。建议：稍后在订阅卡片上手动补抓。", exc=e)
        return {"error": "处理当前榜单失败，订阅已建好，可以稍后手动补抓"}
    if not result.get("ok"):
        reason = str(result.get("reason") or "UNKNOWN")
        return {"error": _BACKFILL_FAILURES.get(reason, (0, f"处理当前榜单失败（{reason}）"))[1]}
    return {key: value for key, value in result.items() if key != "ok"}
