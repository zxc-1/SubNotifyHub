from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
from datetime import timezone
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger
from settings.runtime import get_settings
from tg_bot.infra.telegram_api import tg_send_message

from .fetcher import fetch_hotlist_api_page, fetch_hotlist_html
from .flow_types import HotlistBackfillContext
from .parser import compute_items_hash, parse_hotlist_api_items, parse_hotlist_page
from .resolver import resolve_and_subscribe, resolve_subject_meta
from .rules import (
    auto_state_key,
    auto_state_pref,
    needs_subject_meta,
    read_auto_rules,
    read_backfill_cursor,
    read_baseline_pages,
    read_page_size,
    read_paused,
    read_sub_policy,
    read_top_n,
    should_auto_create_item,
    should_auto_create_meta,
)
from .store import (
    add_seen_many,
    get_auto_state_bulk,
    get_subscription,
    list_ignores,
    list_seen_by_source,
    patch_subscription_filters,
    update_snapshot_success,
    upsert_auto_state,
)

biz = get_biz_logger(__name__)


def _record_auto_attempt(*, list_key: str, subject_id: str, filters: Dict[str, Any], ok: bool, reason: str) -> None:
    """记一次自动订阅尝试（与轮询同一张表、同一个键）。

    手动补抓和 TG「包含当前」处理过的条目，seen 来源记的是 backfill / baseline，轮询不再当漏订补建；
    失败的靠这条记录交给轮询按退避重试（_should_retry_auto），成功的不会被轮询再建一次。
    """
    try:
        upsert_auto_state(
            list_key=list_key,
            subject_id=subject_id,
            prefer_media_type=auto_state_pref(list_key, read_auto_rules(filters)),
            ok=bool(ok),
            reason=str(reason or ""),
        )
    except (sqlite3.Error, OSError) as e:
        biz.warn_once(
            "⚠️ 自动订阅尝试记录写入失败：本次订阅结果不受影响，但失败的条目不会被轮询自动重试。建议：检查数据库锁 / 权限；必要时手动补抓。",
            list_key=list_key,
            subject_id=subject_id,
            错误=type(e).__name__,
        )


async def _fetch_page(*, list_key: str, list_url: str, start: int, count: int) -> Tuple[str, str, List[Any]]:
    st = max(0, int(start or 0))
    ct = max(1, int(count or 20))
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


async def _send_text(chat_id: int, text: str, *, reply_markup: Any = None) -> None:
    try:
        await tg_send_message(chat_id, text, reply_markup=reply_markup)
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：发送消息失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=chat_id,
            错误=type(e).__name__,
        )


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


def _infer_prefer_media_type(list_title: str) -> str:
    label = str(list_title or "")
    if any(key in label for key in ("剧集", "电视剧", "电视", "动画", "综艺", "剧")):
        return "tv"
    if "电影" in label:
        return "movie"
    return ""


async def run_init_baseline_after_subscribe(*, chat_id: int, list_key: str) -> None:
    biz.step("初始化 baseline", i=1, total=3, 聊天ID=chat_id, list_key=list_key)
    sub, filters = _load_subscription(chat_id, list_key)
    if not sub:
        biz.warn("未找到订阅：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 聊天ID=chat_id, list_key=list_key)
        return

    list_url = str(sub.get("list_url") or "")
    page_size = read_page_size(filters)
    pages = read_baseline_pages(filters)
    all_ids: List[str] = []
    first_items: List[Any] = []
    list_title = ""
    fetched_any = False

    for page in range(pages):
        start = page * page_size
        try:
            title, _resolved_url, items = await _fetch_page(list_key=list_key, list_url=list_url, start=start, count=page_size)
        except Exception as e:
            biz.warn_once("热榜 baseline 拉取失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            break
        if page == 0:
            fetched_any = True
            first_items = list(items or [])
        if not list_title:
            list_title = title
        for item in items or []:
            subject_id = str(getattr(item, "subject_id", "") or "").strip()
            if subject_id:
                all_ids.append(subject_id)

    if all_ids:
        add_seen_many(chat_id=chat_id, list_key=list_key, subject_ids=all_ids, source="baseline")
    _persist_snapshot(list_key, list_title=(list_title or list_key), items=first_items)
    try:
        policy = read_sub_policy(filters) or "new_only"
        baseline_attempts = int(filters.get("baseline_attempts") or 0) + 1 if isinstance(filters, dict) else 1
        patch_subscription_filters(
            chat_id=chat_id,
            list_key=list_key,
            patch={
                "sub_policy": policy,
                "page_size": page_size,
                "baseline_ready": bool(fetched_any),
                "baseline_sync_ts": dt.datetime.now(timezone.utc).timestamp(),
                "baseline_attempts": baseline_attempts,
            },
        )
    except (TypeError, ValueError, AttributeError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：更新订阅策略失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=chat_id,
            list_key=list_key,
            错误=type(e).__name__,
        )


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
        patch_subscription_filters(chat_id=chat_id, list_key=list_key, patch={"backfill_cursor": 0})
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


async def _subscribe_backfill_item(ctx: HotlistBackfillContext, item: Any, *, prefer_media_type: str, source_value: str) -> bool:
    """补抓里给一个条目建订阅，并记下这次尝试：失败的交给轮询按退避重试。和轮询一样带上标题和媒体类型提示。"""
    subject_id = str(getattr(item, "subject_id", "") or "").strip()
    try:
        created, reason = await resolve_and_subscribe(
            subject_id,
            title_hint=(str(getattr(item, "title", "") or "")[:120] or None),
            prefer_media_type=(prefer_media_type or None),
            source_tag="🔥 热榜订阅",
            source_label="榜单",
            source_value=source_value,
        )
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：解析并订阅失败，已记为失败、交给轮询重试。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            subject_id=subject_id,
            错误=type(e).__name__,
        )
        created, reason = False, f"exception:{type(e).__name__}"
    _record_auto_attempt(list_key=ctx.list_key, subject_id=subject_id, filters=ctx.filters, ok=bool(created), reason=str(reason or ""))
    return bool(created)


async def _passes_rules(item: Any, *, rules: Dict[str, Any], top_n: Optional[int]) -> bool:
    """这一条是否符合订阅规则；需要条目元信息的规则会多查一次豆瓣。"""
    if not should_auto_create_item(item, rules=rules, fallback_top_n=top_n):
        return False
    if not needs_subject_meta(rules):
        return True
    subject_id = str(getattr(item, "subject_id", "") or "").strip()
    try:
        meta = await resolve_subject_meta(subject_id)
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：解析条目元信息失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            subject_id=subject_id,
            错误=type(e).__name__,
        )
        meta = {}
    return should_auto_create_meta(meta or {}, rules=rules)


def _already_created_ids(ctx: HotlistBackfillContext, pref: str) -> set[str]:
    """这一页里之前已建成功的条目（和轮询同一张尝试记录表、同一个键）。

    重走同一段名次时跳过它们，不再调 MediaHelp、不再推「已订阅」；上次失败的照样再试。
    """
    ids = [str(getattr(item, "subject_id", "") or "").strip() for item in ctx.candidates]
    states = get_auto_state_bulk(list_key=ctx.list_key, subject_ids=[sid for sid in ids if sid])
    return {sid for sid in ids if sid and (states.get(auto_state_key(sid, pref)) or {}).get("last_ok")}


async def _process_backfill_candidates(ctx: HotlistBackfillContext, *, current: bool) -> Dict[str, int]:
    counts = {"created_ok": 0, "created_fail": 0, "skipped": 0, "attempted": 0, "already": 0}
    rules = read_auto_rules(ctx.filters)
    top_n = read_top_n(ctx.filters)
    pref = auto_state_pref(ctx.list_key, rules)
    hint = pref or _infer_prefer_media_type(ctx.list_title or ctx.list_key)
    title = str(ctx.list_title or ctx.list_key)
    source_value = f"{title}（包含当前）" if current else title
    done = _already_created_ids(ctx, pref)
    effective = [item for item in ctx.candidates if not top_n or (getattr(item, "rank", 0) or 0) <= int(top_n)]
    sem = asyncio.Semaphore(int(getattr(get_settings(), "HOTLIST_BACKFILL_CONCURRENCY", 3) or 3))

    async def _one(item: Any) -> None:
        subject_id = str(getattr(item, "subject_id", "") or "").strip()
        if subject_id in done:
            counts["already"] += 1
            return
        if not subject_id or not await _passes_rules(item, rules=rules, top_n=top_n):
            counts["skipped"] += 1
            return
        async with sem:
            counts["attempted"] += 1
            created = await _subscribe_backfill_item(ctx, item, prefer_media_type=hint, source_value=source_value)
        counts["created_ok" if created else "created_fail"] += 1

    await asyncio.gather(*[_one(item) for item in effective])
    # 排在「只取前 N 名」之外的也是不符合规则，算进跳过，汇总才和页面上的「不符合规则 N 个」对得上
    counts["skipped"] += len(ctx.candidates) - len(effective)
    return counts


def _backfill_done_text(ctx: HotlistBackfillContext, summary: Dict[str, int], *, next_cursor: int, count: Optional[int]) -> str:
    title = ctx.list_title or ctx.list_key
    scope = f"范围：{ctx.start + 1}-{ctx.start + len(ctx.items)}"
    scope += f"（前 {count} 名）" if count is not None else f"（页大小 {ctx.page_size}）"
    tally = f"自动建任务：成功 {summary['created_ok']} / 失败 {summary['created_fail']} / 跳过 {summary['skipped']}"
    if summary.get("already"):
        tally += f" / 之前已建过 {summary['already']}"
    if count is not None:
        return f"📥 已按订阅规则处理当前榜单：{title}\n{scope}\n{tally}\n之后补抓从第 {next_cursor + 1} 名起"
    return f"📥 补历史完成：{title}\n{scope}\n{tally}\n下一页：{next_cursor + 1}-{next_cursor + ctx.page_size}"


def _save_cursor(ctx: HotlistBackfillContext, cursor: int) -> None:
    try:
        patch_subscription_filters(chat_id=ctx.chat_id, list_key=ctx.list_key, patch={"backfill_cursor": int(cursor), "page_size": ctx.page_size})
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：更新游标失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=ctx.chat_id,
            list_key=ctx.list_key,
            错误=type(e).__name__,
        )


async def _empty_page_result(ctx: HotlistBackfillContext) -> Dict[str, Any]:
    """这一页没有条目。从中间起抓到了榜单末尾时，游标回到第 1 名：排名变动后挤到前面的条目下次还补抓得到。"""
    title = ctx.list_title or ctx.list_key
    wrapped = ctx.start > 0
    if wrapped:
        _save_cursor(ctx, 0)
        await _send_text(ctx.chat_id, f"ℹ️ 补历史到底了：{title}（第 {ctx.start} 名之后没有条目）\n下次补抓从第 1 名重新开始，之前已建过订阅的会跳过。")
    else:
        await _send_text(ctx.chat_id, f"ℹ️ 补历史为空：{title}（当前榜单没有条目）")
    return {"ok": True, "empty": True, "wrapped": wrapped, "start": ctx.start, "count": 0, "next_cursor": 0 if wrapped else ctx.start}


async def run_backfill_next_page(*, chat_id: int, list_key: str, explicit_start: Optional[int] = None, count: Optional[int] = None) -> Dict[str, Any]:
    """补抓下一页。count 指定时只处理从游标起的 count 条（新订阅的「同时处理当前前 N 名」），游标前进 count，不改存的每页条数。"""
    sub, filters = _load_subscription(chat_id, list_key)
    if not sub:
        return {"ok": False, "reason": "SUB_NOT_FOUND"}

    settings = get_settings()
    if not bool(getattr(settings, "HOTLIST_AUTO_CREATE_SUBS", True)):
        await _send_text(
            chat_id,
            "⚠️ 全局已关闭订阅建任务（HOTLIST_AUTO_CREATE_SUBS=false）：\n补历史不会推进页码，也不会标记已处理。",
        )
        return {"ok": False, "reason": "AUTO_CREATE_GLOBAL_OFF"}

    ctx = HotlistBackfillContext(
        chat_id=chat_id,
        list_key=list_key,
        list_url=str(sub.get("list_url") or ""),
        filters=filters,
        page_size=read_page_size(filters),
        start=max(0, int(explicit_start) if explicit_start is not None else read_backfill_cursor(filters)),
    )
    fetch_count = ctx.page_size if count is None else max(1, int(count))
    try:
        ctx.list_title, ctx.resolved_url, ctx.items = await _fetch_page(
            list_key=ctx.list_key,
            list_url=ctx.list_url,
            start=ctx.start,
            count=fetch_count,
        )
    except Exception as e:
        biz.warn_once("热榜补历史拉取失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        await _send_text(chat_id, f"⚠️ 补历史失败：{list_key}\n原因：{str(e)[:80]}")
        return {"ok": False, "reason": "FETCH_FAILED"}

    if not ctx.items:
        return await _empty_page_result(ctx)

    try:
        ignore = set(list_ignores(chat_id=chat_id, list_key=list_key) or [])
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：读取忽略列表失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=chat_id,
            list_key=list_key,
            错误=type(e).__name__,
        )
        ignore = set()
    ctx.candidates, ctx.candidate_ids = _collect_backfill_candidates(list(ctx.items or []), ignore=ignore)
    if ctx.candidate_ids:
        add_seen_many(chat_id=chat_id, list_key=list_key, subject_ids=ctx.candidate_ids, source="backfill")

    summary = await _process_backfill_candidates(ctx, current=count is not None)
    next_cursor = ctx.start + fetch_count
    _save_cursor(ctx, next_cursor)

    await _send_text(chat_id, _backfill_done_text(ctx, summary, next_cursor=next_cursor, count=count))
    return {
        "ok": True,
        "list_key": list_key,
        "list_title": ctx.list_title or list_key,
        "start": ctx.start,
        "page_size": ctx.page_size,
        "fetched": len(ctx.items),
        "candidates": len(ctx.candidates),
        "attempted": summary["attempted"],
        "created_ok": summary["created_ok"],
        "created_fail": summary["created_fail"],
        "skipped": summary["skipped"],
        "already": summary["already"],
        "next_cursor": next_cursor,
    }
