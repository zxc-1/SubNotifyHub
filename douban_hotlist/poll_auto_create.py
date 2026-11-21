from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from core.logging import get_biz_logger

from . import pending_store, store
from .flow_types import HotlistPollContext, HotlistPollState
from .pending_flow import consume_pending, gather_finished
from .resolver import resolve_and_subscribe
from .rules import auto_state_pref, read_auto_rules

biz = get_biz_logger(__name__)


def _split_auto_key(key: str) -> tuple[str, str]:
    try:
        subject_id, prefer_media_type = str(key).split("::", 1)
        return subject_id.strip(), prefer_media_type.strip().lower()
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_split_auto_key 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_split_auto_key",
            site="_split_auto_key",
            exc_info=True,
        )
        return str(key or "").strip(), ""


def _log_auto_reason_hint(key: str, *, state: HotlistPollState) -> None:
    subject_id, _pref = _split_auto_key(key)
    hint = state.subj_hints.get(key) or {}
    title = str(hint.get("title") or "").strip()
    label = f"〈{title}〉(douban={subject_id})" if title else f"douban={subject_id}"
    reason = str(state.auto_reason.get(key) or "retry").strip().lower()
    if reason == "backfill":
        biz.detail(f"🧾 补漏订阅：{label} 之前已见过但无订阅状态（缺 auto_state），现在补一次")
    elif reason == "new":
        biz.detail(f"🆕 新增订阅：{label} 首次进入窗口，触发自动订阅")
    else:
        biz.detail(f"🔁 重试订阅：{label} 命中重试条件，开始重试")


async def execute_one_auto_subscription(key: str, *, ctx: HotlistPollContext, state: HotlistPollState) -> None:
    subject_id, prefer_media_type = _split_auto_key(key)
    results = []
    for cfg in ctx.subscribers:
        if not cfg.baseline_ready:
            continue
        sub = store.get_subscription(chat_id=cfg.chat_id, list_key=ctx.list_key)
        if not sub or auto_state_pref(ctx.list_key, read_auto_rules(sub["filters"])) != prefer_media_type:
            continue
        blob = state.per_chat.get(cfg.chat_id) or {}
        items = blob.get("unseen_items") or blob.get("window_items") or state.items
        item = next((value for value in items if value.subject_id == subject_id), None)
        if item is None:
            continue
        pending_store.put_pending(chat_id=cfg.chat_id, list_key=ctx.list_key, item=item, source="poll", expected_generation=sub["generation"])
        results.append(
            await consume_pending(
                chat_id=cfg.chat_id,
                list_key=ctx.list_key,
                subject_id=subject_id,
                generation=sub["generation"],
                resolver=resolve_and_subscribe,
                source_value=(state.result.list_title if state.result else ctx.list_key),
            )
        )
    ok = any(result.get("category") in ("created_ok", "already_subscribed") for result in results)
    reason = str(results[-1].get("reason") or "") if results else "no_eligible_subscriber"
    state.auto_results[key] = (ok, reason)


def log_auto_results(state: HotlistPollState) -> None:
    keys = sorted(list(state.auto_need_keys))
    for idx, key in enumerate(keys, start=1):
        ok, reason = state.auto_results.get(key, (False, ""))
        subject_id, prefer_media_type = _split_auto_key(key)
        hint = state.subj_hints.get(key) or {}
        title = str(hint.get("title") or "").strip()
        label = f"〈{title}〉(douban={subject_id})" if title else f"douban={subject_id}"
        reason_kind = str(state.auto_reason.get(key) or "retry").strip().lower()
        if ok:
            message = {
                "new": f"新增订阅成功：{label}",
                "backfill": f"补漏订阅成功：{label}",
                "retry": f"重试订阅成功：{label}",
            }.get(reason_kind, f"auto 订阅成功：{label}")
            biz.ok_item(message, i=idx, total=len(keys), subject_id=subject_id, media=(prefer_media_type or ""), 原因=reason)
        else:
            message = {
                "new": f"新增订阅失败：{label}",
                "backfill": f"补漏订阅失败：{label}",
                "retry": f"重试订阅失败：{label}",
            }.get(reason_kind, f"auto 订阅失败：{label}")
            biz.warn_item(message, i=idx, total=len(keys), subject_id=subject_id, media=(prefer_media_type or ""), 原因=reason)


def _positive_int_setting(settings: Any, name: str, default: int) -> int:
    try:
        return max(1, int(getattr(settings, name, default) or default))
    except (TypeError, ValueError):
        return max(1, int(default))


async def execute_auto_subscriptions(
    ctx: HotlistPollContext,
    state: HotlistPollState,
    *,
    settings: Any,
    executor: Callable[[str], Awaitable[None]],
    on_complete: Callable[[], None],
) -> tuple[int, int]:
    del ctx
    if not state.auto_need_keys:
        return 0, 0
    sem = asyncio.Semaphore(_positive_int_setting(settings, "HOTLIST_AUTO_CREATE_CONCURRENCY", 4))

    async def _one(key: str) -> None:
        async with sem:
            await executor(key)

    results = await gather_finished(_one(key) for key in sorted(state.auto_need_keys))
    for result in results:
        if isinstance(result, Exception):
            raise result
    on_complete()
    ok_count = sum(1 for key in state.auto_need_keys if state.auto_results.get(key, (False, ""))[0])
    fail_count = int(len(state.auto_need_keys)) - int(ok_count)
    state.auto_total = len(state.auto_need_keys)
    state.auto_ok_count = ok_count
    state.auto_fail_count = fail_count
    return ok_count, fail_count


__all__ = ["execute_auto_subscriptions", "execute_one_auto_subscription", "log_auto_results"]
