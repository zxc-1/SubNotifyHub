from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from core.logging import get_biz_logger

from .flow_types import HotlistPollContext, HotlistPollState
from .resolver import resolve_and_subscribe
from .store import upsert_auto_state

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
    hint = state.subj_hints.get(key) or {}
    if not prefer_media_type:
        prefer_media_type = str(hint.get("prefer_media_type") or "")
    _log_auto_reason_hint(key, state=state)
    try:
        ok, reason = await resolve_and_subscribe(
            subject_id,
            title_hint=(str(hint.get("title") or "")[:120] or None),
            prefer_media_type=(prefer_media_type or None),
            source_tag="🔥 热榜订阅",
            source_label="榜单",
            source_value=str((state.result.list_title if state.result else "") or ctx.list_key),
        )
    except Exception as exc:
        biz.warn(
            "自动订阅失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            subject_id=subject_id or key,
            原因=f"{type(exc).__name__}: {str(exc)[:80]}",
        )
        ok, reason = False, "exception"
    state.auto_results[key] = (bool(ok), str(reason or "")[:160])
    try:
        upsert_auto_state(
            list_key=ctx.list_key,
            subject_id=subject_id,
            prefer_media_type=prefer_media_type,
            ok=bool(ok),
            reason=str(reason or ""),
        )
    except Exception:
        biz.warn_once(
            "⚠️ 自动订阅状态写入失败：已忽略（不影响本次订阅结果），但可能影响后续重试/统计。建议：检查数据库锁/权限。",
            key="douban_hotlist:auto_state_upsert_failed",
            list_key=ctx.list_key,
            subject_id=subject_id,
            prefer_media_type=prefer_media_type,
            exc_info=True,
        )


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

    try:
        results = await asyncio.gather(*[_one(key) for key in sorted(list(state.auto_need_keys))], return_exceptions=True)
    except Exception:
        return 0, 0
    for result in results:
        if not isinstance(result, Exception) or isinstance(result, asyncio.CancelledError):
            continue
    on_complete()
    ok_count = sum(1 for key in state.auto_need_keys if state.auto_results.get(key, (False, ""))[0])
    fail_count = int(len(state.auto_need_keys)) - int(ok_count)
    state.auto_total = len(state.auto_need_keys)
    state.auto_ok_count = ok_count
    state.auto_fail_count = fail_count
    return ok_count, fail_count


__all__ = ["execute_auto_subscriptions", "execute_one_auto_subscription", "log_auto_results"]
