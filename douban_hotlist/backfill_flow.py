from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger
from settings.runtime import get_settings
from tg_bot.infra.telegram_api import tg_send_message

from . import automation, pending_store, store
from .baseline_state import initialize_baseline, persist_seen
from .fetcher import fetch_hotlist_api_page, fetch_hotlist_html
from .flow_types import HotlistBackfillContext
from .parser import compute_items_hash, parse_hotlist_api_items, parse_hotlist_page
from .pending_flow import consume_pending, gather_finished, result_counts, set_round_fetched, status_round, subscription_guard
from .resolver import resolve_and_subscribe
from .resolver import resolve_subject_meta as resolve_subject_meta
from .rules import (
    auto_state_key,
    auto_state_pref,
    read_auto_rules,
    read_backfill_cursor,
    read_page_size,
    read_paused,
)
from .store import (
    get_auto_state_bulk,
    get_ignore_sets_bulk,
    get_subscription,
    list_seen_by_source,
    patch_subscription_system_filters,
    update_snapshot_success,
)
from .tmdb_lists import fetch_tmdb_list, is_tmdb_list

biz = get_biz_logger(__name__)


async def _fetch_page(*, list_key: str, list_url: str, start: int, count: int) -> Tuple[str, str, List[Any]]:
    st = max(0, int(start or 0))
    ct = max(1, int(count or 20))
    if is_tmdb_list(list_key):
        if not automation.enabled():
            # 热榜自动化关着：TMDB 榜单不抓，这一页当作没有条目
            return "", list_url, []
        chart = await fetch_tmdb_list(list_key=list_key, count=st + ct)
        return chart.list_title, chart.list_url, list(chart.items[st : st + ct])
    status, data, snip = await fetch_hotlist_api_page(list_key=list_key, start=st, count=ct, list_url=list_url)
    biz.detail("热榜 API 拉取完成", list_key=list_key, start=st, count=ct, status=status, has_json=bool(data is not None))
    if 200 <= int(status) < 300 and data is not None:
        res = parse_hotlist_api_items(list_key=list_key, list_url=list_url, data=data, start=st)
        biz.detail("热榜 API 解析成功", list_key=list_key, start=st, items=len(list(res.items or [])), title=str(res.list_title or ""))
        return str(res.list_title or list_key), str(res.list_url or list_url), list(res.items or [])
    if st != 0:
        raise RuntimeError(f"fetch_collection_items failed: status={status} snip={snip}")
    try:
        html = await fetch_hotlist_html(list_url)
        res2 = parse_hotlist_page(list_url, html)
    except (TypeError, AttributeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：HTML 回退失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            list_key=list_key,
            错误=type(e).__name__,
        )
        raise RuntimeError(f"fetch_collection_items failed: status={status} snip={snip}") from e
    biz.detail("热榜 HTML 回退解析成功", list_key=list_key, items=len(list(res2.items or [])), title=str(res2.list_title or ""))
    return str(res2.list_title or list_key), str(res2.list_url or list_url), list(res2.items or [])


def _load_subscription(chat_id: int, list_key: str) -> tuple[Optional[dict[str, Any]], dict[str, Any]]:
    sub = get_subscription(chat_id=chat_id, list_key=list_key)
    filters = sub.get("filters") if isinstance(sub, dict) else {}
    return sub, filters if isinstance(filters, dict) else {}


async def _send_text(chat_id: int, text: str, *, reply_markup: Any = None) -> bool:
    try:
        await tg_send_message(chat_id, text, reply_markup=reply_markup)
    except Exception as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：发送消息失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=chat_id,
            错误=type(e).__name__,
        )
        return False
    return True


def _persist_snapshot(list_key: str, *, list_title: str, items: List[Any]) -> None:
    try:
        if not items:
            return
        update_snapshot_success(
            list_key=list_key,
            list_title=(list_title or list_key),
            items=items,
            items_hash=compute_items_hash(items),
        )
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：更新快照失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            list_key=list_key,
            错误=type(e).__name__,
        )


async def run_init_baseline_after_subscribe(*, chat_id: int, list_key: str) -> None:
    sub, filters = _load_subscription(chat_id, list_key)
    if not sub:
        return
    result = await initialize_baseline(sub=sub, fetch_page=_fetch_page)
    _persist_snapshot(list_key, list_title=result["title"] or list_key, items=result["first_items"])


def _clamp_current_count(limit: Any) -> int:
    try:
        return max(1, min(50, int(limit or 10)))
    except (TypeError, ValueError):
        return 10


async def run_include_current_once_after_subscribe(*, chat_id: int, list_key: str, limit: int = 10) -> Dict[str, Any]:
    """按订阅规则处理当前榜单前 limit 名：和补抓走同一条路径（看规则、忽略列表、已建过的不重复建），游标前进 limit。"""
    return await run_backfill_next_page(chat_id=chat_id, list_key=list_key, explicit_start=0, count=_clamp_current_count(limit))


async def run_first_round_with_current(*, chat_id: int, list_key: str, count: int = 10) -> Dict[str, Any]:
    """新订阅「带上当前前 N 名」：先做基线（订阅时的榜单都记为已见），再按订阅规则处理前 N 名。

    TG「订阅（包含当前）」和网页链接订阅共用，两步串行，不再并发基线和处理当前两个任务。
    """
    await run_init_baseline_after_subscribe(chat_id=chat_id, list_key=list_key)
    return await run_include_current_once_after_subscribe(chat_id=chat_id, list_key=list_key, limit=count)


def subscription_paused(*, chat_id: int, list_key: str) -> bool:
    _sub, filters = _load_subscription(chat_id, list_key)
    return read_paused(filters)


def count_paused_pending(*, chat_id: int, list_key: str, filters: Dict[str, Any]) -> int:
    """暂停期间上榜（seen 来源 paused）、至今没有建成订阅的条目数。"""
    ids = list_seen_by_source(chat_id=chat_id, list_key=list_key, source="paused")
    if not ids:
        return 0
    pref = auto_state_pref(list_key, read_auto_rules(filters))
    states = get_auto_state_bulk(list_key=list_key, subject_ids=ids)
    return sum(1 for sid in ids if not (states.get(auto_state_key(sid, pref)) or {}).get("last_ok"))


def rewind_backfill_after_resume(*, chat_id: int, list_key: str) -> Dict[str, Any]:
    """恢复订阅时：暂停期间上榜、还没建订阅的条目可能排在补抓游标前面，游标回到第 1 名，补抓才够得着。

    已建过订阅的条目补抓时会跳过，回退不会重复建。
    """
    _sub, filters = _load_subscription(chat_id, list_key)
    pending = count_paused_pending(chat_id=chat_id, list_key=list_key, filters=filters)
    reset = pending > 0 and read_backfill_cursor(filters) > 0
    if reset:
        patch_subscription_system_filters(chat_id=chat_id, list_key=list_key, patch={"backfill_cursor": 0})
    return {"backfill_reset": reset, "paused_pending": pending}


def _collect_backfill_candidates(items: List[Any], *, ignore: set[str]) -> tuple[List[Any], List[str]]:
    candidates: List[Any] = []
    candidate_ids: List[str] = []
    for item in items:
        subject_id = str(getattr(item, "subject_id", "") or "").strip()
        if not subject_id or subject_id in ignore:
            continue
        candidates.append(item)
        candidate_ids.append(subject_id)
    return candidates, candidate_ids


async def _process_backfill_candidates(ctx: HotlistBackfillContext, *, current: bool) -> Dict[str, int]:
    sub = get_subscription(chat_id=ctx.chat_id, list_key=ctx.list_key)
    if not sub:
        raise LookupError("subscription_deleted")
    sem = asyncio.Semaphore(max(1, int(getattr(get_settings(), "HOTLIST_BACKFILL_CONCURRENCY", 3) or 3)))

    async def one(item):
        async with sem:
            return await consume_pending(
                chat_id=ctx.chat_id,
                list_key=ctx.list_key,
                subject_id=item.subject_id,
                generation=sub["generation"],
                resolver=resolve_and_subscribe,
                manual=True,
                source_value=ctx.list_title or ctx.list_key,
            )

    results = await gather_finished(one(item) for item in ctx.candidates)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    summary = result_counts(results)
    summary["state_write_failed"] = any(result.get("state_write_failed") for result in results)
    return summary


def _backfill_done_text(ctx: HotlistBackfillContext, summary: Dict[str, int], *, next_cursor: int, count: Optional[int]) -> str:
    title = ctx.list_title or ctx.list_key
    scope = f"范围：{ctx.start + 1}-{ctx.start + len(ctx.items)}"
    scope += f"（前 {count} 名）" if count is not None else f"（页大小 {ctx.page_size}）"
    tally = f"自动建任务：成功 {summary['created_ok']} / 失败 {summary['created_fail']} / 跳过 {summary['skipped']}"
    tally += f" / 待重试 {summary.get('metadata_pending', 0)}"
    if summary.get("already"):
        tally += f" / 之前已建过 {summary['already']}"
    if count is not None:
        return f"📥 已按订阅规则处理当前榜单：{title}\n{scope}\n{tally}\n之后补抓从第 {next_cursor + 1} 名起"
    return f"📥 补历史完成：{title}\n{scope}\n{tally}\n下一页：{next_cursor + 1}-{next_cursor + ctx.page_size}"


async def _run_backfill_locked(*, sub, explicit_start, count):
    chat_id, list_key, filters = sub["chat_id"], sub["list_key"], sub["filters"]
    if not bool(getattr(get_settings(), "HOTLIST_AUTO_CREATE_SUBS", True)):
        return {"ok": False, "reason": "AUTO_CREATE_GLOBAL_OFF"}
    ctx = HotlistBackfillContext(
        chat_id=chat_id,
        list_key=list_key,
        list_url=sub["list_url"],
        filters=filters,
        page_size=read_page_size(filters),
        start=max(0, int(explicit_start) if explicit_start is not None else read_backfill_cursor(filters)),
    )
    fetch_count = ctx.page_size if count is None else max(1, int(count))
    try:
        ctx.list_title, ctx.resolved_url, ctx.items = await _fetch_page(list_key=list_key, list_url=ctx.list_url, start=ctx.start, count=fetch_count)
    except Exception as exc:
        biz.warn("热榜补抓拉取失败：本页未完成，请稍后重试", list_key=list_key, 原因=type(exc).__name__)
        return {"ok": False, "reason": "FETCH_FAILED"}
    # All admissions commit before seen or a cursor can advance.
    set_round_fetched(chat_id=chat_id, list_key=list_key, fetched=len(ctx.items), expected_generation=sub["generation"])
    ignore = get_ignore_sets_bulk(list_key=list_key, chat_ids=[chat_id]).get(chat_id, set())
    ctx.candidates, ctx.candidate_ids = _collect_backfill_candidates(ctx.items, ignore=ignore)
    for item in ctx.candidates:
        pending_store.put_pending(chat_id=chat_id, list_key=list_key, item=item, source="backfill", expected_generation=sub["generation"])
    summary = await _process_backfill_candidates(ctx, current=count is not None)
    if summary.pop("state_write_failed", False):
        return {"ok": False, "reason": "STATE_WRITE_FAILED", **summary}
    next_cursor = ctx.start + fetch_count if ctx.items else 0
    persist_seen(
        chat_id=chat_id,
        list_key=list_key,
        subject_ids=[item.subject_id for item in ctx.items],
        source="backfill",
        generation=sub["generation"],
        expected_cursor=read_backfill_cursor(filters),
        patch={"backfill_cursor": next_cursor},
    )
    notified = await _send_text(chat_id, _backfill_done_text(ctx, summary, next_cursor=next_cursor, count=count))
    return {
        "ok": True,
        "list_key": list_key,
        "list_title": ctx.list_title or list_key,
        "start": ctx.start,
        "page_size": ctx.page_size,
        "fetched": len(ctx.items),
        "candidates": len(ctx.candidates),
        **summary,
        "next_cursor": next_cursor,
        "notification_failed": not notified,
        **({"empty": True, "wrapped": ctx.start > 0, "count": 0} if not ctx.items else {}),
    }


async def run_backfill_next_page(*, chat_id: int, list_key: str, explicit_start: Optional[int] = None, count: Optional[int] = None) -> Dict[str, Any]:
    sub, filters = _load_subscription(chat_id, list_key)
    if not sub:
        return {"ok": False, "reason": "SUB_NOT_FOUND"}
    expected_cursor = read_backfill_cursor(filters)
    try:
        async with subscription_guard("hotlist_page", f"{chat_id}:{list_key}"):
            current = get_subscription(chat_id=chat_id, list_key=list_key)
            if not current or current["generation"] != sub["generation"]:
                return {"ok": False, "reason": "SUBSCRIPTION_CHANGED"}
            if read_backfill_cursor(current["filters"]) != expected_cursor:
                return {"ok": True, "already_processed": True, "next_cursor": read_backfill_cursor(current["filters"])}
            with status_round(current, "backfill"):
                return await _run_backfill_locked(sub=current, explicit_start=explicit_start, count=count)
    except pending_store.PendingCapacityError:
        return {"ok": False, "reason": "PENDING_CAPACITY"}
    except (store.SubscriptionConflictError, store.SubscriptionNotFoundError):
        return {"ok": False, "reason": "SUBSCRIPTION_CHANGED"}
    except Exception as exc:
        biz.warn("热榜补抓状态提交失败：请检查状态存储后重试本页", list_key=list_key, 原因=type(exc).__name__)
        return {"ok": False, "reason": "STATE_WRITE_FAILED"}
