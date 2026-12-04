from __future__ import annotations

import asyncio
import inspect
import time
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger, get_biz_logger_adapter
from core.metrics import metrics
from settings.runtime import get_settings

from . import automation, pending_store, poll_auto_create, poll_fetch, poll_prepare, store
from .baseline_state import advance_poll_baseline, initialize_baseline, persist_seen
from .config_state import effective_scan_count
from .flow_types import HotlistPollContext, HotlistPollState, HotlistSubscriberConfig
from .models import HotlistItem, HotlistResult
from .parser import compute_items_hash
from .pending_flow import consume_due, consume_pending, new_status_round, publish_status_round, set_round_fetched, use_status_round
from .resolver import resolve_subject_meta
from .rules import auto_state_key as _auto_state_key
from .rules import auto_state_pref as _infer_pref_from_rules
from .rules_eval import (
    needs_subject_meta,
    read_flags,
    read_paused,
    should_auto_create_item,
    should_auto_create_meta,
)
from .store import (
    add_seen_many,
    get_auto_state_bulk,
    get_ignore_sets_bulk,
    get_seen_in_bulk,
    get_seen_without_catch_up_bulk,
    get_snapshot,
    patch_subscription_filters,
    update_snapshot_error,
    update_snapshot_success,
)

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


def _mono() -> float:
    return float(time.monotonic())


def _is_retryable_reason(reason: str) -> bool:
    value = str(reason or "").strip().lower()
    if not value:
        return True
    if value.startswith("exception"):
        return True
    if value.startswith("native_failed:"):
        return True
    if value.startswith("mediahelp_failed:exception"):
        return True
    if value.startswith("mediahelp_failed:timeout"):
        return True
    if value in ("no_tmdb", "no_imdb_no_title_match"):
        return True
    if value.startswith("mediahelp_failed:"):
        return True
    return False


def _should_retry_auto(*, state: dict, now_ts: float, settings: Any) -> bool:
    try:
        if not state or bool(state.get("last_ok")):
            return False
        reason = str(state.get("last_reason") or "").strip()
        if not _is_retryable_reason(reason):
            return False
        attempts = int(state.get("attempt_count") or 0)
        max_attempts = int(getattr(settings, "HOTLIST_AUTO_RETRY_MAX_ATTEMPTS", 12) or 12)
        if attempts >= max_attempts:
            return False
        next_retry = state.get("next_retry_ts")
        try:
            next_retry_f = float(next_retry) if next_retry is not None else None
        except Exception:
            next_retry_f = None
        if next_retry_f is not None:
            return now_ts >= next_retry_f
        last_try = state.get("last_try_ts")
        last_try_f = float(last_try) if last_try is not None else None
        if last_try_f is None:
            return True
        reason_lower = str(reason or "").lower()
        if reason_lower.startswith(("exception", "native_failed:", "mediahelp_failed:exception", "mediahelp_failed:timeout")):
            base = float(getattr(settings, "HOTLIST_AUTO_RETRY_BASE_SEC", 1800) or 1800)
        elif reason_lower in ("no_tmdb", "no_imdb_no_title_match"):
            base = float(getattr(settings, "HOTLIST_AUTO_RETRY_BASE_NO_MATCH_SEC", 21600) or 21600)
        else:
            base = float(getattr(settings, "HOTLIST_AUTO_RETRY_BASE_OTHER_SEC", 7200) or 7200)
        cap = float(getattr(settings, "HOTLIST_AUTO_RETRY_CAP_SEC", 604800) or 604800)
        wait = min(cap, base * (2 ** max(0, min(6, attempts - 1))))
        return (now_ts - last_try_f) >= wait
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_should_retry_auto 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_should_retry_auto",
            site="_should_retry_auto",
            exc_info=True,
        )
        return False


async def fetch_and_parse_page(*, list_key: str, list_url: str, count: int = 20) -> Optional[HotlistResult]:
    return await poll_fetch.fetch_and_parse_page(list_key=list_key, list_url=list_url, count=count)


def _load_prev_hash(list_key: str) -> str:
    try:
        prev_snap = get_snapshot(list_key)
    except Exception:
        return ""
    return str((prev_snap or {}).get("last_hash") or "")


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "on"):
        return True
    if text in ("0", "false", "no", "n", "off"):
        return False
    return default


def _build_subscriber_config(list_key: str, sub: Dict[str, Any]) -> Optional[HotlistSubscriberConfig]:
    return poll_prepare.build_subscriber_config(list_key, sub)


def _build_poll_context(*, list_key: str, list_url: str, task_registry: Any = None) -> Optional[HotlistPollContext]:
    return poll_prepare.build_poll_context(list_key=list_key, list_url=list_url, task_registry=task_registry)


def _chat_ids(ctx: HotlistPollContext) -> List[int]:
    return [cfg.chat_id for cfg in ctx.subscribers]


async def _fetch_poll_state(ctx: HotlistPollContext) -> Optional[HotlistPollState]:
    state = HotlistPollState()
    started_at = _mono()
    try:
        state.result = await fetch_and_parse_page(list_key=ctx.list_key, list_url=ctx.list_url, count=ctx.wanted_count)
    except Exception as e:
        biz.fail(
            "抓取榜单失败：请求/解析过程中发生异常。建议：检查豆瓣/代理网络连通性与限流情况，必要时稍后重试或降低抓取频率。",
            stage="douban_poll",
            榜单=ctx.list_key,
            原因=f"{type(e).__name__}: {str(e)[:100]}",
            exc_info=True,
        )
        update_snapshot_error(list_key=ctx.list_key, reason="fetch_exception", detail=str(e)[:200])
        metrics.inc("hotlist_fetch_error")
        return None
    if not state.result:
        biz.warn("榜单数据为空：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 榜单=ctx.list_key)
        update_snapshot_error(list_key=ctx.list_key, reason="empty_parse", detail="no result")
        metrics.inc("hotlist_empty")
        return None
    state.items = list(state.result.items or [])
    try:
        state.items_hash = compute_items_hash(state.items)
    except Exception as e:
        biz.warn(
            "计算榜单哈希失败，使用空哈希值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            榜单=ctx.list_key,
            原因=type(e).__name__,
        )
        state.items_hash = ""
    update_snapshot_success(
        list_key=ctx.list_key,
        list_title=state.result.list_title,
        items=state.items,
        items_hash=state.items_hash,
    )
    metrics.observe("hotlist_poll_ms", (_mono() - started_at) * 1000.0)
    biz.ok("抓取完成", items=len(state.items), list_title=str(state.result.list_title or ""))
    return state


def _lookup_auto_state(auto_state_map: dict[str, dict[str, Any]], subject_id: str, prefer_media_type: str) -> dict[str, Any]:
    return auto_state_map.get(_auto_state_key(subject_id, prefer_media_type)) or auto_state_map.get(_auto_state_key(subject_id, "")) or {}


def _reason_priority(reason: str) -> int:
    return {"new": 3, "backfill": 2, "retry": 1}.get(str(reason or "").strip().lower(), 0)


def _set_auto_reason(auto_reason: dict[str, str], key: str, reason: str) -> None:
    normalized = str(reason or "").strip().lower() or "retry"
    old_reason = auto_reason.get(key)
    if not old_reason or _reason_priority(normalized) > _reason_priority(old_reason):
        auto_reason[key] = normalized


def _build_window_state(ctx: HotlistPollContext, state: HotlistPollState) -> dict[str, dict[str, Any]]:
    ignores_map = get_ignore_sets_bulk(list_key=ctx.list_key, chat_ids=_chat_ids(ctx))
    union_ids: set[str] = set()
    for cfg in ctx.subscribers:
        ignore_set = ignores_map.get(cfg.chat_id) or set()
        window = max(cfg.page_size, int(cfg.top_n or 0))
        window_items = state.items[: max(1, min(100, window))]
        window_ids = []
        for item in window_items:
            subject_id = str(getattr(item, "subject_id", "") or "").strip()
            if not subject_id or subject_id in ignore_set:
                continue
            window_ids.append(subject_id)
        union_ids.update(window_ids)
        state.per_chat[cfg.chat_id] = {
            "cfg": cfg,
            "ignore": ignore_set,
            "window_items": window_items,
            "window_ids": window_ids,
            "unseen_items": [],
        }
    state.seen_map = get_seen_in_bulk(list_key=ctx.list_key, chat_ids=_chat_ids(ctx), subject_ids=list(union_ids))
    state.seen_without_catch_up = get_seen_without_catch_up_bulk(list_key=ctx.list_key, chat_ids=_chat_ids(ctx), subject_ids=list(union_ids))
    return get_auto_state_bulk(list_key=ctx.list_key, subject_ids=list(union_ids))


def _build_unseen_items(
    *,
    list_key: str,
    settings: Any,
    now_ts: float,
    blob: dict[str, Any],
    auto_state_map: dict[str, dict[str, Any]],
) -> List[HotlistItem]:
    cfg: HotlistSubscriberConfig = blob.get("cfg")
    # 自动建订阅候选（含失败重试）只从这里来；暂停时一个都不出，seen 由 _advance_seen_and_baseline 照常推进
    if not cfg.baseline_ready or not cfg.auto_on or cfg.paused:
        return []
    ignore_set = blob.get("ignore") or set()
    seen = blob.get("seen") or set()
    no_catch_up = blob.get("seen_without_catch_up") or set()
    pref = _infer_pref_from_rules(list_key, cfg.auto_rules or {})
    unseen: List[HotlistItem] = []
    for item in blob.get("window_items") or []:
        subject_id = str(getattr(item, "subject_id", "") or "").strip()
        if not subject_id or subject_id in ignore_set:
            continue
        if subject_id in seen:
            state = _lookup_auto_state(auto_state_map, subject_id, pref)
            if not _should_revisit_seen(state=state, no_catch_up=subject_id in no_catch_up, now_ts=now_ts, settings=settings):
                continue
        unseen.append(item)
    return unseen


def _should_revisit_seen(*, state: dict[str, Any], no_catch_up: bool, now_ts: float, settings: Any) -> bool:
    """已见条目要不要再处理：尝试过的按重试规则；没尝试过的只在它不是基线 / 手动补抓 / 暂停期间记下的时候补漏。"""
    if state:
        return _should_retry_auto(state=state, now_ts=now_ts, settings=settings)
    return not no_catch_up


def _register_auto_candidate(
    *,
    list_key: str,
    blob: dict[str, Any],
    item: HotlistItem,
    auto_state_map: dict[str, dict[str, Any]],
    state: HotlistPollState,
    meta_need_ids: set[str],
    defer_meta: bool = True,
) -> None:
    cfg: HotlistSubscriberConfig = blob.get("cfg")
    subject_id = str(item.subject_id or "").strip()
    if not should_auto_create_item(item, rules=cfg.auto_rules, fallback_top_n=cfg.top_n):
        return
    pref = _infer_pref_from_rules(list_key, cfg.auto_rules)
    key = _auto_state_key(subject_id, pref)
    state.subj_hints.setdefault(key, {"title": str(getattr(item, "title", "") or ""), "prefer_media_type": pref})
    seen = blob.get("seen") or set()
    in_seen = subject_id in seen
    has_state = bool(_lookup_auto_state(auto_state_map, subject_id, pref)) if in_seen else False
    if not in_seen:
        _set_auto_reason(state.auto_reason, key, "new")
    elif not has_state:
        _set_auto_reason(state.auto_reason, key, "backfill")
    else:
        _set_auto_reason(state.auto_reason, key, "retry")
    if defer_meta and needs_subject_meta(cfg.auto_rules):
        meta_need_ids.add(subject_id)
    else:
        state.auto_need_keys.add(key)


def _collect_auto_candidates(
    ctx: HotlistPollContext,
    state: HotlistPollState,
    *,
    auto_state_map: dict[str, dict[str, Any]],
    settings: Any,
    now_ts: float,
    auto_enabled_global: bool,
) -> set[str]:
    meta_need_ids: set[str] = set()
    for chat_id, blob in state.per_chat.items():
        cfg: HotlistSubscriberConfig = blob.get("cfg")
        blob["seen"] = state.seen_map.get(chat_id) or set()
        blob["seen_without_catch_up"] = state.seen_without_catch_up.get(chat_id) or set()
        if not (auto_enabled_global and cfg.auto_on):
            continue
        unseen_items = _build_unseen_items(list_key=ctx.list_key, settings=settings, now_ts=now_ts, blob=blob, auto_state_map=auto_state_map)
        blob["unseen_items"] = unseen_items
        for item in unseen_items:
            _register_auto_candidate(list_key=ctx.list_key, blob=blob, item=item, auto_state_map=auto_state_map, state=state, meta_need_ids=meta_need_ids)
    return meta_need_ids


def _positive_int_setting(settings: Any, name: str, default: int) -> int:
    try:
        return max(1, int(getattr(settings, name, default) or default))
    except (TypeError, ValueError):
        return max(1, int(default))


async def _load_meta_cache(meta_need_ids: set[str], *, settings: Any) -> dict[str, dict[str, Any]]:
    if not meta_need_ids:
        return {}
    meta_cache: dict[str, dict[str, Any]] = {}
    sem = asyncio.Semaphore(_positive_int_setting(settings, "HOTLIST_META_CONCURRENCY", 6))

    async def _one(subject_id: str) -> None:
        async with sem:
            try:
                meta_cache[subject_id] = await resolve_subject_meta(subject_id)
            except Exception as e:
                biz.warn(
                    "获取条目元数据失败，使用空数据：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    subject_id=subject_id,
                    原因=type(e).__name__,
                )
                meta_cache[subject_id] = {"imdb_id": "", "year": None, "media_type_hint": "", "tags": []}

    try:
        results = await asyncio.gather(*[_one(subject_id) for subject_id in list(meta_need_ids)], return_exceptions=True)
    except Exception as e:
        biz.warn("批量获取元数据失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__)
        return meta_cache
    for result in results:
        if not isinstance(result, Exception) or isinstance(result, asyncio.CancelledError):
            continue
        biz.warn_once(
            "⚠️ 非关键异常已忽略：批量获取元数据出现异常（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(result).__name__,
            exc_info=result,
        )
    return meta_cache


def _apply_meta_rules(
    ctx: HotlistPollContext,
    state: HotlistPollState,
    *,
    meta_need_ids: set[str],
    auto_state_map: dict[str, dict[str, Any]],
    auto_enabled_global: bool,
) -> None:
    for _chat_id, blob in state.per_chat.items():
        cfg: HotlistSubscriberConfig = blob.get("cfg")
        if not (auto_enabled_global and cfg.auto_on and cfg.baseline_ready) or cfg.paused:
            continue
        if not needs_subject_meta(cfg.auto_rules):
            continue
        for item in blob.get("unseen_items") or []:
            subject_id = str(item.subject_id or "").strip()
            if not subject_id or subject_id not in meta_need_ids:
                continue
            if not should_auto_create_item(item, rules=cfg.auto_rules, fallback_top_n=cfg.top_n):
                continue
            if not should_auto_create_meta(state.meta_cache.get(subject_id) or {}, rules=cfg.auto_rules):
                continue
            _register_auto_candidate(
                list_key=ctx.list_key,
                blob=blob,
                item=item,
                auto_state_map=auto_state_map,
                state=state,
                meta_need_ids=set(),
                defer_meta=False,
            )


def _baseline_pending(ctx: HotlistPollContext) -> bool:
    return any(not cfg.baseline_ready for cfg in ctx.subscribers)


def _need_seen_write(state: HotlistPollState) -> bool:
    for chat_id, blob in state.per_chat.items():
        seen = state.seen_map.get(int(chat_id)) or set()
        for subject_id in blob.get("window_ids") or []:
            if subject_id not in seen:
                return True
    return False


def _can_short_circuit(ctx: HotlistPollContext, state: HotlistPollState) -> bool:
    return str(ctx.prev_hash or "") == str(state.items_hash or "") and not _baseline_pending(ctx) and not state.auto_need_keys and not _need_seen_write(state)


async def _execute_auto_subscriptions(ctx: HotlistPollContext, state: HotlistPollState, *, settings: Any) -> tuple[int, int]:
    execute_impl = poll_auto_create.execute_auto_subscriptions

    async def _executor(key: str) -> None:
        await poll_auto_create.execute_one_auto_subscription(key, ctx=ctx, state=state)

    def _on_complete() -> None:
        poll_auto_create.log_auto_results(state)

    try:
        if "executor" in inspect.signature(execute_impl).parameters:
            return await execute_impl(
                ctx,
                state,
                settings=settings,
                executor=_executor,
                on_complete=_on_complete,
            )
        return await execute_impl(ctx, state, settings=settings)
    except Exception as exc:
        biz.warn("批量自动订阅失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(exc).__name__)
        return 0, 0


def _count_auto_reasons(state: HotlistPollState) -> tuple[int, int, int]:
    keys = state.auto_need_keys
    return (
        sum(1 for key in keys if state.auto_reason.get(key) == "new"),
        sum(1 for key in keys if state.auto_reason.get(key) == "backfill"),
        sum(1 for key in keys if state.auto_reason.get(key) == "retry"),
    )


def _advance_seen_and_baseline(ctx: HotlistPollContext, state: HotlistPollState, *, now_ts: float) -> None:
    for chat_id, blob in state.per_chat.items():
        cfg: HotlistSubscriberConfig = blob.get("cfg")
        window_ids = list(blob.get("window_ids") or [])
        if not window_ids:
            continue
        if not cfg.baseline_ready:
            seen_written = add_seen_many(chat_id=chat_id, list_key=ctx.list_key, subject_ids=window_ids, source="baseline_poll")
            if seen_written <= 0:
                biz.warn(
                    "基线 seen 写入未成功：暂不标记 baseline_ready，等待下次轮询重试。建议检查数据库锁/权限与热榜 seen 表状态。",
                    聊天ID=chat_id,
                    榜单=ctx.list_key,
                    条目数=len(window_ids),
                )
                continue
            try:
                patch_subscription_filters(chat_id=chat_id, list_key=ctx.list_key, patch={"baseline_ready": True, "baseline_sync_ts": now_ts})
            except Exception as e:
                biz.warn("基线同步状态保存失败（将在下次轮询时自动修复）：详情见字段。", 聊天ID=chat_id, 榜单=ctx.list_key, 原因=type(e).__name__)
            continue
        seen = state.seen_map.get(int(chat_id)) or set()
        if all(subject_id in seen for subject_id in window_ids):
            continue
        # 暂停期间上榜的记成 paused：恢复后不补建，需要时手动补抓
        add_seen_many(chat_id=chat_id, list_key=ctx.list_key, subject_ids=window_ids, source="paused" if cfg.paused else "poll")


async def _process_subscriber_items(*, sub, items, fetched_count, consumed_ids=frozenset()):
    chat_id, list_key = sub["chat_id"], sub["list_key"]
    generation = sub["generation"]
    window = items[: effective_scan_count(sub["filters"])]
    initial = not sub["filters"].get("baseline_ready", True)
    if initial:
        from .backfill_flow import _fetch_page

        baseline = await initialize_baseline(sub=sub, fetch_page=_fetch_page, first_items=items, first_count=fetched_count, source="baseline_poll")
        set_round_fetched(chat_id=chat_id, list_key=list_key, fetched=baseline["fetched"], expected_generation=generation)
        return
    baseline_ids = advance_poll_baseline(sub=sub, items=window, fetched_count=fetched_count)
    set_round_fetched(chat_id=chat_id, list_key=list_key, fetched=len(window), expected_generation=generation)
    current = store.get_subscription(chat_id=chat_id, list_key=list_key)
    if not current or current["generation"] != generation:
        return
    filters = current["filters"]
    ids = [item.subject_id for item in window]
    seen = store.get_seen_in(chat_id=chat_id, list_key=list_key, subject_ids=ids)
    no_catch = store.get_seen_without_catch_up_bulk(list_key=list_key, chat_ids=[chat_id], subject_ids=ids).get(chat_id, set())
    ignores = store.get_ignore_sets_bulk(list_key=list_key, chat_ids=[chat_id]).get(chat_id, set())
    active = bool(getattr(get_settings(), "HOTLIST_AUTO_CREATE_SUBS", True)) and read_flags(filters)[2] and not read_paused(filters)
    if active:
        pending = (filters.get("_hotlist_state") or {}).get("pending") or {}
        for item in window:
            sid = item.subject_id
            if sid in ignores or sid in baseline_ids or sid in pending or sid in consumed_ids or (sid in seen and sid in no_catch):
                continue
            # Admission precedes every ordinary seen write, including shared-success dedup.
            pending_store.put_pending(chat_id=chat_id, list_key=list_key, item=item, source="poll", expected_generation=generation)
            await consume_pending(chat_id=chat_id, list_key=list_key, subject_id=sid, generation=generation, resolver=poll_auto_create.resolve_and_subscribe)
    persist_seen(chat_id=chat_id, list_key=list_key, subject_ids=ids, source="paused" if read_paused(filters) else "poll", generation=generation)


async def run_process_one_list(*, list_key: str, list_url: str, task_registry: Any = None) -> None:
    with automation.poll_round():
        await _process_one_list(list_key=list_key, list_url=list_url, task_registry=task_registry)


async def _process_one_list(*, list_key: str, list_url: str, task_registry: Any = None) -> None:
    ctx = _build_poll_context(list_key=list_key, list_url=list_url, task_registry=task_registry)
    if not ctx:
        return
    # Durable retries do not depend on the current list, snapshot hash, or rank.
    consumed, rounds = {}, {}
    try:
        state = await _fetch_poll_state(ctx)
        for cfg in ctx.subscribers:
            sub = store.get_subscription(chat_id=cfg.chat_id, list_key=ctx.list_key)
            if not sub:
                continue
            round_state = new_status_round(sub, "poll")
            rounds[cfg.chat_id] = round_state
            with use_status_round(round_state):
                if state is not None:
                    pending_store.refresh_pending_items(chat_id=cfg.chat_id, list_key=ctx.list_key, items=state.items, expected_generation=sub["generation"])
                results = await consume_due(chat_id=cfg.chat_id, list_key=ctx.list_key, resolver=poll_auto_create.resolve_and_subscribe)
            consumed[cfg.chat_id] = {result["subject_id"] for result in results}
        if state is None:
            return
        for chat_id, round_state in rounds.items():
            sub = store.get_subscription(chat_id=chat_id, list_key=ctx.list_key)
            if sub and sub["generation"] == round_state.generation:
                with use_status_round(round_state):
                    try:
                        await _process_subscriber_items(sub=sub, items=state.items, fetched_count=ctx.wanted_count, consumed_ids=consumed[chat_id])
                    except pending_store.PendingCapacityError:
                        round_state.reason = "pending_capacity"
                        biz.warn("热榜订阅待办已满：本轮将继续处理其他订阅", chat_id=chat_id, list_key=list_key)
                    except (store.SubscriptionConflictError, store.SubscriptionNotFoundError):
                        round_state.reason = "subscription_changed"
    finally:
        for round_state in rounds.values():
            publish_status_round(round_state)
