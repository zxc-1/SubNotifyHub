"""持久待办的共享消费入口；不在数据库事务内执行网络 await。"""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import uuid4

from application.usecases.subscription_entrypoints import native_selected
from forward_bridge.mediahelp_instance import assert_mediahelp_target_current, mediahelp_target
from forward_bridge.subscription_coordination import coordination_guard
from forward_bridge.subscription_identity import SubscriptionStateUnavailable
from tg_bot.storage import db

from . import automation, pending_store, store, store_automation_ops
from .evaluation import evaluate_item, evaluate_rules
from .instance_state import pending_attempts, subscription_instance_key
from .models import HotlistItem
from .rules import auto_state_pref, read_auto_rules, read_top_n
from .store_shared import biz
from .subscription_executor import NativePermit, reconcile_native, use_native_permit

Resolver = Callable[..., Awaitable[tuple[bool, str]]]


@dataclass
class StatusRound:
    chat_id: int
    list_key: str
    generation: str
    source: str
    run_id: str = field(default_factory=lambda: uuid4().hex)
    counts: dict[str, int] = field(default_factory=lambda: {key: 0 for key in pending_store.COUNTERS})
    reason: str = ""
    started_ts: float = field(default_factory=lambda: pending_store._now())


_status_round: ContextVar[StatusRound | None] = ContextVar("hotlist_status_round", default=None)


def new_status_round(sub, source):
    return StatusRound(sub["chat_id"], sub["list_key"], sub["generation"], source)


@contextmanager
def use_status_round(round_state):
    token = _status_round.set(round_state)
    try:
        yield round_state
    finally:
        _status_round.reset(token)


def publish_status_round(round_state):
    def mutate(_conn, filters):
        status = pending_store._status(filters)
        # Keep only the last completed poll and backfill; pending summaries and
        # successful external effects come from the latest locked state.
        runs = {key: value for key, value in (status.get("runs") or {}).items() if key in ("poll", "backfill")}
        snapshot = {**round_state.counts, "run_id": round_state.run_id, "reason": round_state.reason, "completed_ts": pending_store._now()}
        runs[round_state.source] = snapshot
        status.update(round_state.counts)
        status.update(run_id=round_state.run_id, source=round_state.source, runs=runs)
        if not status["pending_count"]:
            status["reason"] = round_state.reason

    try:
        store.mutate_subscription_filters(
            chat_id=round_state.chat_id, list_key=round_state.list_key, mutator=mutate, expected_generation=round_state.generation
        )
    except (store.SubscriptionConflictError, store.SubscriptionNotFoundError):
        return
    _record_history(round_state)


def _record_history(round_state):
    if not automation.enabled():
        return
    run = {**round_state.counts, "run_id": round_state.run_id, "chat_id": round_state.chat_id, "list_key": round_state.list_key}
    run.update(source=round_state.source, reason=round_state.reason, started_ts=round_state.started_ts, completed_ts=pending_store._now())
    try:
        store_automation_ops.record_run(run)
    except sqlite3.Error as exc:
        biz.warn(
            "热榜运行历史写入失败：本轮结果已保存在订阅状态里，历史列表缺这一轮。建议检查数据库是否可写。",
            list_key=round_state.list_key,
            原因=type(exc).__name__,
        )


@contextmanager
def status_round(sub, source):
    round_state = new_status_round(sub, source)
    try:
        with use_status_round(round_state):
            yield round_state
    finally:
        publish_status_round(round_state)


def set_round_fetched(*, chat_id, list_key, fetched, expected_generation):
    current = _status_round.get()
    if current is not None:
        current.counts["fetched"] = fetched
    else:
        pending_store.set_fetched(chat_id=chat_id, list_key=list_key, fetched=fetched, expected_generation=expected_generation)


def subscription_guard(namespace: str, key: str):
    return coordination_guard(namespace, key, root=Path(db._db_path()).parent / ".hotlist-locks")


async def gather_finished(awaitables):
    tasks = [asyncio.create_task(value) for value in awaitables]
    try:
        results = await asyncio.gather(*tasks, return_exceptions=True)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
    return results


def result_counts(results: list[dict[str, Any]]) -> dict[str, int]:
    counts = {key: 0 for key in pending_store.COUNTERS if key != "fetched"}
    for result in results:
        category = result.get("category")
        if category in counts:
            counts[category] += 1
    counts.update(
        already=counts["already_subscribed"],
        skipped=counts["rule_rejected"],
        attempted=counts["created_ok"] + counts["created_fail"],
    )
    return counts


def _load_row(chat_id, list_key, subject_id, generation):
    sub = store.get_subscription(chat_id=chat_id, list_key=list_key)
    if not sub or sub["generation"] != generation:
        return None, None
    row = ((sub["filters"].get("_hotlist_state") or {}).get("pending") or {}).get(subject_id)
    return sub, row


def _record_round_result(category, reason):
    current = _status_round.get()
    if current is not None:
        if category in current.counts:
            current.counts[category] += 1
        current.reason = reason


def _finish(chat_id, list_key, subject_id, generation, category, reason, **kwargs):
    current = _status_round.get()
    pending_store.finish_pending(
        chat_id=chat_id,
        list_key=list_key,
        subject_id=subject_id,
        generation=generation,
        category=category,
        reason=reason,
        record_status=current is None,
        **kwargs,
    )
    _record_round_result(category, reason)
    return {"category": category, "reason": reason}


def _blocked(sub, *, subject_id, manual):
    def read(conn, filters):
        return pending_store.blocked_reason(conn, filters, chat_id=sub["chat_id"], list_key=sub["list_key"], subject_id=subject_id, manual=manual)

    return store.mutate_subscription_filters(chat_id=sub["chat_id"], list_key=sub["list_key"], mutator=read, expected_generation=sub["generation"])


async def _resolve(item, sub, *, manual, resolver, source_value, expected_item, read_only=False):
    from forward_bridge.subscription_mutation import observe_subscription_mutations, subscription_mutation_target

    def authorize(action, media_type, tmdb_id):
        return pending_store.authorize_pending(
            chat_id=sub["chat_id"],
            list_key=sub["list_key"],
            subject_id=item.subject_id,
            expected_generation=sub["generation"],
            expected_version=sub["rules_version"],
            manual=manual,
            action=action,
            media_type=media_type,
            tmdb_id=tmdb_id,
            expected_item=expected_item,
            target=subscription_mutation_target(media_type, tmdb_id),
        )

    if native_selected():

        def reserve(target, replay_matches):
            return pending_store.reserve_pending(
                chat_id=sub["chat_id"],
                list_key=sub["list_key"],
                subject_id=item.subject_id,
                expected_generation=sub["generation"],
                expected_version=sub["rules_version"],
                manual=manual,
                action="ensure",
                media_type=target["media_type"],
                tmdb_id=target["tmdb_id"],
                expected_item=expected_item,
                target=target,
                replay_matches=replay_matches,
            )

        permit = NativePermit(sub["chat_id"], sub["list_key"], item.subject_id, sub["generation"], sub["rules_version"], reserve)
        observation_context = use_native_permit(permit)
    else:
        observation_context = observe_subscription_mutations(authorize, read_only=read_only)

    with observation_context as observation:
        try:
            ok, reason = await resolver(
                item.subject_id,
                title_hint=item.title or None,
                year_hint=item.year,
                media_type_hint=item.media_type or None,
                prefer_media_type=auto_state_pref(sub["list_key"], read_auto_rules(sub["filters"])) or None,
                source_tag="🔥 热榜订阅",
                source_label="榜单",
                source_value=source_value or sub["list_key"],
            )
        except Exception as exc:
            ok, reason = False, f"exception:{type(exc).__name__}"
    return ok, observation.denied_reason or reason, observation.submitted


def _precheck(sub, row, *, subject_id, manual, finish):
    if not sub or not row:
        return {"category": "", "reason": "subscription_changed"}
    if pending_store.shared_success(list_key=sub["list_key"], subject_id=subject_id, filters=sub["filters"]):
        return finish("already_subscribed", "already_subscribed", terminal=True)
    blocked = _blocked(sub, subject_id=subject_id, manual=manual)
    if blocked:
        return finish("rule_rejected" if blocked == "ignored" else "metadata_pending", blocked, terminal=blocked == "ignored")
    return None


def _resolution_result(sub, *, ok, reason, submitted, finish):
    if reason == "state_write_failed":
        return {**finish("metadata_pending", reason), "state_write_failed": True}
    if ok:
        return finish(
            "created_ok" if submitted else "already_subscribed",
            reason,
            terminal=True,
            success=True,
            prefer_media_type=auto_state_pref(sub["list_key"], read_auto_rules(sub["filters"])),
        )
    if reason == "already_subscribed":
        return finish("already_subscribed", reason, terminal=True)
    if reason == automation.BLACKLISTED:
        return finish("rule_rejected", reason, terminal=True)
    return finish(
        "created_fail" if submitted else "metadata_pending", reason or "unresolved", metadata_attempt=not submitted, rules_version=sub["rules_version"]
    )


def _apply_metadata(item, meta):
    if item.year is None:
        item.year = meta.get("year")
    if not item.media_type:
        item.media_type = meta.get("media_type_hint")


def _defer_retry(sub, row, *, subject_id, decision, respect_retry):
    attempts = pending_attempts(row)
    unchanged = row.get("rules_version") == sub["rules_version"]
    legacy_exhaustion = row.get("reason") == "create_budget_exhausted" and row.get("next_retry_ts") is None
    retry = row.get("next_retry_ts")
    waiting = (
        respect_retry
        and unchanged
        and row.get("instance_key", subscription_instance_key()) == subscription_instance_key()
        and row.get("reason") not in ("paused", "global_auto_off", "auto_off")
        and not legacy_exhaustion
        and (retry is None or float(retry) > pending_store._now())
    )
    if not row.get("evidence_pending"):
        return waiting
    pending_store.update_pending(
        chat_id=sub["chat_id"], list_key=sub["list_key"], subject_id=subject_id, patch={"evidence_pending": False}, expected_generation=sub["generation"]
    )
    return waiting and attempts > 0 and decision.status != "reject"


_REEVALUATE = object()


async def _reconcile_exhausted(sub, *, chat_id, list_key, subject_id, generation, finish):
    from forward_bridge.subscription_workflow import reconcile_subscription_target

    permit = pending_store.reconciliation_permit(chat_id=chat_id, list_key=list_key, subject_id=subject_id, generation=generation)
    if native_selected():
        ok, reason = await reconcile_native(permit, chat_id)
    else:
        ok, reason = await reconcile_subscription_target(permit)
        assert_mediahelp_target_current()
    return _resolution_result(sub, ok=ok, reason=reason, submitted=0, finish=finish)


async def _prepare_attempt(*, chat_id, list_key, subject_id, generation, manual, respect_retry, finish):
    """Return (early_result, None) or (None, (sub, row, item, read_only)) for the next evaluation."""
    sub, row = _load_row(chat_id, list_key, subject_id, generation)
    precheck = _precheck(sub, row, subject_id=subject_id, manual=manual, finish=finish)
    if precheck is not None:
        return precheck, None
    item = HotlistItem(**row["item"])
    item.rank = row.get("admitted_rank")
    known = evaluate_rules(item, rules=read_auto_rules(sub["filters"]), fallback_top_n=read_top_n(sub["filters"]))
    if _defer_retry(sub, row, subject_id=subject_id, decision=known, respect_retry=respect_retry):
        return {"category": "", "reason": "backoff"}, None
    read_only = pending_store.creation_budget_exhausted(chat_id=chat_id, list_key=list_key, subject_id=subject_id, generation=generation)
    if read_only and known.status != "reject":
        return await _reconcile_exhausted(sub, chat_id=chat_id, list_key=list_key, subject_id=subject_id, generation=generation, finish=finish), None
    return None, (sub, row, item, read_only)


async def _evaluate_attempt(sub, row, item, *, read_only, finish):
    """Return (result_or_REEVALUATE, None) or (None, metadata) when the item may be submitted."""
    try:
        decision, meta = await evaluate_item(item, rules=read_auto_rules(sub["filters"]), fallback_top_n=read_top_n(sub["filters"]))
    except Exception as exc:
        return finish("metadata_pending", f"metadata:{type(exc).__name__}", metadata_attempt=True, rules_version=sub["rules_version"]), None
    current, current_row = _load_row(sub["chat_id"], sub["list_key"], item.subject_id, sub["generation"])
    if not current:
        return {"category": "", "reason": "subscription_changed"}, None
    if current["rules_version"] != sub["rules_version"] or (current_row and current_row["item"] != row["item"]):
        return _REEVALUATE, None
    if decision.status == "reject":
        try:
            return finish("rule_rejected", ",".join(decision.reasons), terminal=True, rules_version=sub["rules_version"], expected_item=row["item"]), None
        except store.SubscriptionConflictError:
            return _REEVALUATE, None
    if decision.status == "defer":
        reason = "create_budget_exhausted" if read_only else ",".join(decision.reasons)
        return finish("metadata_pending", reason, metadata_attempt=True, rules_version=sub["rules_version"]), None
    return None, meta


def _defer_to_next_round(sub, subject_id):
    # Due again immediately: the cap delays the item without counting a failed attempt.
    pending_store.update_pending(
        chat_id=sub["chat_id"],
        list_key=sub["list_key"],
        subject_id=subject_id,
        patch={"reason": automation.ROUND_LIMIT, "next_retry_ts": pending_store._now()},
        expected_generation=sub["generation"],
    )
    _record_round_result("metadata_pending", automation.ROUND_LIMIT)
    return {"category": "", "reason": automation.ROUND_LIMIT}


async def _submit_attempt(sub, row, item, meta, *, manual, resolver, source_value, read_only, finish):
    _apply_metadata(item, meta)
    with automation.creation_slot(manual=manual) as record:
        if record is None:
            return _defer_to_next_round(sub, item.subject_id)
        ok, reason, submitted = await _resolve(
            item, sub, manual=manual, resolver=resolver, source_value=source_value, expected_item=row["item"], read_only=read_only
        )
        record(bool(submitted))
    if not native_selected():
        assert_mediahelp_target_current()
    if reason == "reevaluate":
        return _REEVALUATE
    return _resolution_result(sub, ok=ok, reason=reason, submitted=submitted, finish=finish)


async def _consume_locked(*, chat_id, list_key, subject_id, generation, resolver, manual, source_value, respect_retry):
    finish = partial(_finish, chat_id, list_key, subject_id, generation)
    for _ in range(4):
        early, prepared = await _prepare_attempt(
            chat_id=chat_id, list_key=list_key, subject_id=subject_id, generation=generation, manual=manual, respect_retry=respect_retry, finish=finish
        )
        if early is not None:
            return early
        sub, row, item, read_only = prepared
        result, meta = await _evaluate_attempt(sub, row, item, read_only=read_only, finish=finish)
        if result is None:
            result = await _submit_attempt(
                sub, row, item, meta, manual=manual, resolver=resolver, source_value=source_value, read_only=read_only, finish=finish
            )
        if result is not _REEVALUATE:
            return result
    return _finish(chat_id, list_key, subject_id, generation, "metadata_pending", "reevaluate")


async def consume_pending(
    *,
    chat_id: int,
    list_key: str,
    subject_id: str,
    generation: str,
    resolver: Resolver,
    manual: bool = False,
    source_value: str = "",
    respect_retry: bool = False,
) -> dict[str, Any]:
    try:
        async with subscription_guard("hotlist_pending", f"{chat_id}:{list_key}:{generation}:{subject_id}"):
            with nullcontext() if native_selected() else mediahelp_target():
                return await _consume_locked(
                    chat_id=chat_id,
                    list_key=list_key,
                    subject_id=subject_id,
                    generation=generation,
                    resolver=resolver,
                    manual=manual,
                    source_value=source_value,
                    respect_retry=respect_retry,
                )
    except SubscriptionStateUnavailable as exc:
        _record_round_result("metadata_pending", str(exc))
        return {"category": "metadata_pending", "reason": str(exc)}
    except (store.SubscriptionConflictError, store.SubscriptionNotFoundError):
        return {"category": "", "reason": "subscription_changed"}
    except Exception as exc:
        # The pending row remains authoritative when the final local write fails.
        biz.warn("热榜待办处理未能完成：请检查条目状态及异常原因", list_key=list_key, subject_id=subject_id, 原因=type(exc).__name__)
        try:
            pending_store.update_pending(
                chat_id=chat_id, list_key=list_key, subject_id=subject_id, patch={"reason": "state_write_failed"}, expected_generation=generation
            )
        except Exception as state_error:
            biz.warn("热榜待办的失败原因未能写入：请检查状态存储是否可写", list_key=list_key, subject_id=subject_id, 原因=type(state_error).__name__)
        _record_round_result("metadata_pending", "state_write_failed")
        return {"category": "metadata_pending", "reason": "state_write_failed", "state_write_failed": True}


async def consume_due(*, chat_id: int, list_key: str, resolver: Resolver, reset: bool = True):
    sub = store.get_subscription(chat_id=chat_id, list_key=list_key)
    if not sub:
        return []
    if reset and _status_round.get() is None:
        pending_store.reset_status(chat_id=chat_id, list_key=list_key, expected_generation=sub["generation"])
    results = []
    for row in pending_store.list_due_pending(chat_id=chat_id, list_key=list_key):
        result = await consume_pending(
            chat_id=chat_id, list_key=list_key, subject_id=row["item"]["subject_id"], generation=sub["generation"], resolver=resolver, respect_retry=True
        )
        results.append({**result, "subject_id": row["item"]["subject_id"]})
    return results
