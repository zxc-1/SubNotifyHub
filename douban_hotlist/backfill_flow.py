from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
from collections import defaultdict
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
    auto_state_pref,
    needs_subject_meta,
    read_auto_rules,
    read_backfill_cursor,
    read_baseline_pages,
    read_page_size,
    read_sub_policy,
    read_top_n,
    should_auto_create_item,
    should_auto_create_meta,
)
from .store import (
    add_seen_many,
    get_snapshot,
    get_subscription,
    list_ignores,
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


def _utc_now_text() -> str:
    try:
        return dt.datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError) as e:
        biz.warn_once("⚠️ 非关键异常已忽略：格式化时间失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 错误=type(e).__name__)
        return ""


def _safe_html_link(url: str, text: str) -> str:
    try:
        import html as _html

        target = str(url or "").strip()
        label = str(text or "").strip()
        if not target or not label:
            return _html.escape(label, quote=False)
        return f'<a href="{_html.escape(target, quote=True)}">{_html.escape(label, quote=False)}</a>'
    except (TypeError, ImportError) as e:
        biz.warn_once("⚠️ 非关键异常已忽略：构建 HTML 链接失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 错误=type(e).__name__)
        return str(text or "")


def _item_icon(list_title_or_key: str) -> str:
    try:
        title = str(list_title_or_key or "")
    except (TypeError, AttributeError) as e:
        biz.warn_once("⚠️ 非关键异常已忽略：获取图标失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 错误=type(e).__name__)
        return "🎬"
    return "🎞️" if "电影" in title else "🎬"


def _format_rating(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f" ⭐{float(value):.1f}"
    except (TypeError, ValueError) as e:
        biz.warn_once("⚠️ 非关键异常已忽略：格式化评分失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 错误=type(e).__name__)
        text = str(value or "").strip()
        return f" ⭐{text}" if text else ""


def _build_preview_lines(items: List[Any], *, max_n: int = 3, icon: str = "🎬") -> List[str]:
    total = len(items or [])
    lines = [f"👀 预览（{min(max_n, total)}/{total}）"]
    for idx, item in enumerate(list(items or [])[: min(max_n, total)], start=1):
        title = str(getattr(item, "title", "") or "").strip() or f"subject {getattr(item, 'subject_id', '')}"
        url = str(getattr(item, "url", "") or "").strip()
        lines.append(f"{idx}) {icon} {_safe_html_link(url, title)}{_format_rating(getattr(item, 'rating', None))}")
    if total > min(max_n, total):
        lines.append(f"… 其余 {total - min(max_n, total)} 条（点下方展开）")
    return lines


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


def _build_include_current_expand_keyboard(chat_id: int, list_key: str, list_title: str, list_url: str, now_text: str, items: List[Any]) -> Any:
    hidden = max(0, len(items) - min(3, len(items)))
    if hidden <= 0:
        return None
    try:
        from tg_bot.callbacks.prefixes import CBPrefix
        from tg_bot.storage.tables.callback_tokens import put_payload

        payload = {
            "kind": "hotlist_sub_receipt",
            "chat_id": int(chat_id),
            "user_id": 0,
            "list_key": str(list_key),
            "list_title": list_title,
            "list_url": list_url,
            "ts": now_text,
            "items": [
                {
                    "title": str(getattr(item, "title", "") or ""),
                    "url": str(getattr(item, "url", "") or ""),
                    "rating": getattr(item, "rating", None),
                }
                for item in (items or [])
            ],
        }
        token = put_payload(payload, ttl_sec=86400)
    except (TypeError, ValueError, ImportError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：构建展开按钮失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            错误=type(e).__name__,
        )
        return None
    return {"inline_keyboard": [[{"text": f"展开其余 {hidden} 条", "callback_data": f"{CBPrefix.HOTLIST}exp:{token}"}]]}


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


def _collect_subject_items(items: List[Any]) -> List[Any]:
    out: List[Any] = []
    for item in items:
        if str(getattr(item, "subject_id", "") or "").strip():
            out.append(item)
    return out


async def _resolve_include_current_items(ctx: HotlistBackfillContext) -> Dict[str, Any]:
    settings = get_settings()
    candidates = _collect_subject_items(ctx.items)
    ok_cnt = 0
    fail_cnt = 0
    skipped_cnt = 0
    reason_cnt: Dict[str, int] = defaultdict(int)
    reason_samples: Dict[str, str] = {}
    rule_skipped = max(0, len(ctx.items) - len(candidates))
    sem = asyncio.Semaphore(int(getattr(settings, "HOTLIST_AUTO_CREATE_CONCURRENCY", 4) or 4))
    prefer_media_type = _infer_prefer_media_type(ctx.list_title or ctx.list_key)

    async def _one(item: Any) -> None:
        nonlocal ok_cnt, fail_cnt, skipped_cnt
        subject_id = str(getattr(item, "subject_id", "") or "").strip()
        if not subject_id:
            skipped_cnt += 1
            reason_cnt["no_subject_id"] += 1
            return
        async with sem:
            try:
                biz.detail(
                    "▶️ 开始解析条目",
                    subject_id=subject_id,
                    title=str(getattr(item, "title", "") or "")[:80] or None,
                    prefer_media_type=prefer_media_type or None,
                )
                ok, reason = await resolve_and_subscribe(
                    subject_id,
                    title_hint=str(getattr(item, "title", "") or ""),
                    prefer_media_type=prefer_media_type,
                    source_tag="🔥 热榜订阅",
                    source_label="榜单",
                    source_value=f"{ctx.list_title or ctx.list_key}（包含当前）",
                )
            except Exception as e:
                biz.fail(
                    "热榜 include_current 解析并订阅崩溃：resolve_and_subscribe 执行过程中发生异常。"
                    "建议：查看 traceback，检查 TMDB/MediaHelp 配置与网络连通性。",
                    subject_id=subject_id,
                    exc_info=True,
                )
                message = str(getattr(e, "message", "") or str(e) or "").strip()
                ok, reason = (False, f"exception:{message[:120]}") if message else (False, "exception")
        # 这批条目已记成基线、轮询不会当漏订补建；失败的靠尝试记录交给轮询按退避重试
        _record_auto_attempt(list_key=ctx.list_key, subject_id=subject_id, filters=ctx.filters, ok=bool(ok), reason=str(reason or ""))
        if ok:
            ok_cnt += 1
            biz.ok("✅ 条目解析成功", subject_id=subject_id)
            return
        reason_text = str(reason or "").strip() or "unknown"
        base_reason = reason_text.split(":", 1)[0]
        if base_reason in ("no_imdb", "no_tmdb", "empty_subject_id"):
            skipped_cnt += 1
        else:
            fail_cnt += 1
        reason_cnt[base_reason] += 1
        if reason_text and base_reason not in reason_samples:
            reason_samples[base_reason] = reason_text
        biz.detail("条目解析未成功", subject_id=subject_id, 原因=reason_text[:120] or None)

    try:
        results = await asyncio.gather(*[_one(item) for item in candidates], return_exceptions=True)
    except (RuntimeError, ValueError) as e:
        biz.warn("热榜包含当前批量处理失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 错误=type(e).__name__)
        results = []
    for result in results:
        if not isinstance(result, Exception):
            continue
        biz.warn_once(
            "⚠️ 非关键异常已忽略：热榜批量处理出现异常（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(result).__name__,
            exc_info=result,
        )

    biz.ok(
        "📥 包含当前：处理完成",
        chat_id=ctx.chat_id,
        list_key=ctx.list_key,
        total=len(ctx.items),
        成功=ok_cnt,
        失败=fail_cnt,
        跳过=int(rule_skipped) + int(skipped_cnt),
    )
    return {
        "ok": True,
        "ok_cnt": ok_cnt,
        "fail_cnt": fail_cnt,
        "skipped": int(rule_skipped) + int(skipped_cnt),
        "rule_skipped": int(rule_skipped),
        "total": len(ctx.items),
        "reason_cnt": dict(reason_cnt),
    }


async def _send_include_current_receipt(ctx: HotlistBackfillContext) -> None:
    total = len(ctx.items)
    title = str(ctx.list_title or ctx.list_key)
    hotlist_url = str(ctx.resolved_url or ctx.list_url or "").strip()
    now_text = _utc_now_text()
    lines = ["🔥📌 热榜订阅已创建"]
    lines.append(_safe_html_link(hotlist_url, f"【{title}】") if hotlist_url else f"【{title}】")
    lines.append("")
    if total > 0:
        lines.append(f"📥 包含当前：{total} 条已入队（自动解析 → 自动建订阅）")
        lines.append("")
        lines.extend(_build_preview_lines(ctx.items, max_n=3, icon=_item_icon(title)))
    else:
        lines.append("📥 包含当前：当前榜单为空")
    lines.append("")
    lines.append(f"🕒 {now_text}")
    reply_markup = _build_include_current_expand_keyboard(ctx.chat_id, ctx.list_key, title, hotlist_url, now_text, ctx.items)
    await _send_text(ctx.chat_id, "\n".join([line for line in lines if line is not None]), reply_markup=reply_markup)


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


async def run_include_current_once_after_subscribe(*, chat_id: int, list_key: str, limit: int = 10) -> Dict[str, Any]:
    biz.step(
        "首次订阅回填：尝试把当前榜单条目也创建一次订阅任务",
        i=1,
        total=2,
        事件="include_current_once",
        chat_id=chat_id,
        list_key=list_key,
        limit=limit,
    )
    sub, filters = _load_subscription(chat_id, list_key)
    if not sub:
        return {"ok": False, "reason": "SUB_NOT_FOUND"}

    settings = get_settings()
    if not bool(getattr(settings, "HOTLIST_AUTO_CREATE_SUBS", True)):
        await _send_text(
            chat_id,
            "\n".join(
                [
                    "🔥📌 热榜订阅已创建",
                    f"【{list_key}】",
                    "",
                    "📥 包含当前：当前环境已关闭自动建任务，未处理当前榜单。",
                    "",
                    f"🕒 {_utc_now_text()}",
                ]
            ),
        )
        return {"ok": False, "reason": "AUTO_CREATE_GLOBAL_OFF"}

    ctx = HotlistBackfillContext(
        chat_id=chat_id,
        list_key=list_key,
        list_url=str(sub.get("list_url") or ""),
        filters=filters,
        limit=max(1, min(50, int(limit or 10))),
    )
    try:
        ctx.list_title, ctx.resolved_url, fetched = await _fetch_page(
            list_key=ctx.list_key,
            list_url=ctx.list_url,
            start=0,
            count=max(ctx.limit, 10),
        )
    except Exception:
        biz.fail(
            "热榜 include_current 拉取失败：无法读取当前榜单数据。建议：检查豆瓣/代理网络连通性与限流情况，稍后重试或关闭包含当前选项。",
            list_key=list_key,
            exc_info=True,
        )
        await _send_text(
            chat_id,
            "\n".join(
                [
                    "🔥📌 热榜订阅已创建",
                    f"【{list_key}】",
                    "",
                    "📥 包含当前：未能读取当前榜单（可稍后再试）",
                    "",
                    f"🕒 {_utc_now_text()}",
                ]
            ),
        )
        return {"ok": False, "reason": "FETCH_FAILED"}

    ctx.items = list(fetched or [])[: ctx.limit]
    snap_before = get_snapshot(list_key) or {}
    _persist_snapshot(list_key, list_title=(ctx.list_title or list_key), items=ctx.items)
    snap_after = get_snapshot(list_key) or {}
    biz.ok(
        "📥 包含当前：已拉取榜单",
        stage="hotlist_backfill",
        chat_id=chat_id,
        list_key=list_key,
        title=ctx.list_title,
        total_items=len(ctx.items),
        limit=ctx.limit,
    )
    biz.detail(
        "快照一致性检查",
        list_key=list_key,
        fetch_items=len(ctx.items),
        snapshot_before=len(list(snap_before.get("last_items") or [])),
        snapshot_after=len(list(snap_after.get("last_items") or [])),
    )
    await _send_include_current_receipt(ctx)
    if not ctx.items:
        return {"ok": True, "reason": "EMPTY"}
    return await _resolve_include_current_items(ctx)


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


async def _subscribe_backfill_item(ctx: HotlistBackfillContext, subject_id: str) -> bool:
    """补抓里给一个条目建订阅，并记下这次尝试：失败的交给轮询按退避重试。"""
    try:
        created, reason = await resolve_and_subscribe(
            subject_id,
            source_tag="🔥 热榜订阅",
            source_label="榜单",
            source_value=str(ctx.list_title or ctx.list_key),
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


async def _process_backfill_candidates(ctx: HotlistBackfillContext) -> Dict[str, int]:
    ok = 0
    fail = 0
    skipped = 0
    attempted = 0
    rules = read_auto_rules(ctx.filters)
    top_n = read_top_n(ctx.filters)
    effective = [item for item in ctx.candidates if not top_n or (getattr(item, "rank", 0) or 0) <= int(top_n)]
    sem = asyncio.Semaphore(int(getattr(get_settings(), "HOTLIST_BACKFILL_CONCURRENCY", 3) or 3))

    async def _one(item: Any) -> None:
        nonlocal ok, fail, skipped, attempted
        subject_id = str(getattr(item, "subject_id", "") or "").strip()
        if not subject_id:
            skipped += 1
            return
        if not should_auto_create_item(item, rules=rules, fallback_top_n=top_n):
            skipped += 1
            return
        if needs_subject_meta(rules):
            try:
                meta = await resolve_subject_meta(subject_id)
            except (TypeError, ValueError) as e:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：解析条目元信息失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    subject_id=subject_id,
                    错误=type(e).__name__,
                )
                meta = {}
            if not should_auto_create_meta(meta or {}, rules=rules):
                skipped += 1
                return
        async with sem:
            attempted += 1
            created = await _subscribe_backfill_item(ctx, subject_id)
        if created:
            ok += 1
        else:
            fail += 1

    await asyncio.gather(*[_one(item) for item in effective])
    return {"created_ok": ok, "created_fail": fail, "skipped": skipped, "attempted": attempted}


def _backfill_done_text(ctx: HotlistBackfillContext, summary: Dict[str, int], *, next_cursor: int, count: Optional[int]) -> str:
    title = ctx.list_title or ctx.list_key
    scope = f"范围：{ctx.start + 1}-{ctx.start + len(ctx.items)}"
    scope += f"（前 {count} 名）" if count is not None else f"（页大小 {ctx.page_size}）"
    return (
        f"📥 补历史完成：{title}\n"
        f"{scope}\n"
        f"自动建任务：成功 {summary['created_ok']} / 失败 {summary['created_fail']} / 跳过 {summary['skipped']}\n"
        f"下一页：{next_cursor + 1}-{next_cursor + ctx.page_size}"
    )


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
        await _send_text(chat_id, f"ℹ️ 补历史为空：{ctx.list_title or list_key}（start={ctx.start}）")
        return {"ok": True, "empty": True, "start": ctx.start, "count": 0}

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

    summary = await _process_backfill_candidates(ctx)
    next_cursor = ctx.start + fetch_count
    try:
        patch_subscription_filters(chat_id=chat_id, list_key=list_key, patch={"backfill_cursor": next_cursor, "page_size": ctx.page_size})
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：更新游标失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            聊天ID=chat_id,
            list_key=list_key,
            错误=type(e).__name__,
        )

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
        "next_cursor": next_cursor,
    }
