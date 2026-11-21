"""每订阅待办：在配置同一 SQLite 写事务内逐项修改。"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from typing import Any

from settings.runtime import get_settings

from . import store
from .config_state import ensure_state, subscription_metadata
from .models import HotlistItem
from .rules import auto_state_pref, read_auto_rules, read_flags, read_paused, read_top_n
from .store_shared import _now

COUNTERS = ("fetched", "already_subscribed", "rule_rejected", "metadata_pending", "created_ok", "created_fail")


class PendingCapacityError(ValueError):
    pass


def rule_fingerprint(filters: dict[str, Any]) -> str:
    payload = {"rules": read_auto_rules(filters), "top_n": read_top_n(filters)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _pending(filters):
    return ensure_state(filters).setdefault("pending", {})


def _status(filters):
    result = ensure_state(filters).setdefault("status", {})
    for key in COUNTERS:
        result.setdefault(key, 0)
    result.setdefault("last_subscription_success", None)
    entries = list(_pending(filters).values())
    result["pending_count"] = len(entries)
    due = [float(row["next_retry_ts"]) for row in entries if row.get("next_retry_ts") is not None]
    result["next_retry_ts"] = min(due) if due else None
    if entries:
        result["reason"] = str(entries[0].get("reason") or "")
    else:
        result.setdefault("reason", "")
    return result


def reset_status(*, chat_id: int, list_key: str, fetched: int = 0, expected_generation: str | None = None):
    def mutate(_conn, filters):
        status = _status(filters)
        status.update({key: 0 for key in COUNTERS})
        status["fetched"] = fetched

    return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def set_fetched(*, chat_id: int, list_key: str, fetched: int, expected_generation: str | None = None):
    def mutate(_conn, filters):
        _status(filters)["fetched"] = fetched

    store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def put_pending(*, chat_id: int, list_key: str, item: HotlistItem, source: str, capacity: int = 1000, expected_generation: str | None = None) -> dict[str, Any]:
    sid = str(item.subject_id)

    def mutate(_conn, filters):
        pending = _pending(filters)
        if sid not in pending:
            if len(pending) >= capacity:
                raise PendingCapacityError("pending_capacity")
            pending[sid] = {
                "chat_id": chat_id,
                "list_key": list_key,
                "item": item.to_dict(),
                "source": source,
                "admitted_rank": item.rank,
                "admitted_at": _now(),
                "rules_version": subscription_metadata(filters)["rules_version"],
                "rule_fingerprint": rule_fingerprint(filters),
                "metadata_attempts": 0,
                "create_attempts": 0,
                "reason": "admitted",
                "next_retry_ts": _now(),
            }
        _status(filters)
        return copy.deepcopy(pending[sid])

    return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def update_pending(*, chat_id: int, list_key: str, subject_id: str, patch: dict[str, Any], expected_generation: str | None = None):
    def mutate(_conn, filters):
        row = _pending(filters).get(subject_id)
        if row is not None:
            row.update(patch)
        _status(filters)
        return copy.deepcopy(row)

    return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def remove_pending(*, chat_id: int, list_key: str, subject_id: str, expected_generation: str | None = None):
    def mutate(_conn, filters):
        _pending(filters).pop(subject_id, None)
        _status(filters)

    store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def list_due_pending(*, chat_id: int, list_key: str, now: float | None = None) -> list[dict[str, Any]]:
    sub = store.get_subscription(chat_id=chat_id, list_key=list_key)
    if not sub:
        return []
    filters = sub["filters"]
    version = sub["rules_version"]
    ts = _now() if now is None else now
    entries = (filters.get("_hotlist_state") or {}).get("pending") or {}
    return [
        copy.deepcopy(row)
        for row in entries.values()
        if row.get("rules_version") != version
        or (row.get("next_retry_ts") is not None and float(row["next_retry_ts"]) <= ts)
        or row.get("reason") in ("paused", "global_auto_off", "auto_off")
    ]


def shared_success(*, list_key: str, subject_id: str, filters: dict[str, Any]) -> bool:
    pref = auto_state_pref(list_key, read_auto_rules(filters))
    states = store.get_auto_state_bulk(list_key=list_key, subject_ids=[subject_id])
    return bool((states.get(f"{subject_id}::{pref}") or {}).get("last_ok"))


def authorize_pending(
    *, chat_id: int, list_key: str, subject_id: str, expected_generation: str, expected_version: int, manual: bool, action: str, media_type: str, tmdb_id: int
) -> str | None:
    def mutate(conn, filters):
        metadata = subscription_metadata(filters)
        if metadata["rules_version"] != expected_version:
            return "reevaluate"
        pending = _pending(filters).get(subject_id)
        if pending is None:
            return "pending_missing"
        reason = blocked_reason(conn, filters, chat_id=chat_id, list_key=list_key, subject_id=subject_id, manual=manual)
        if reason:
            return reason
        pref = auto_state_pref(list_key, read_auto_rules(filters))
        shared = conn.execute(
            "SELECT last_ok,attempt_count FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (list_key, subject_id, pref),
        ).fetchone()
        if shared and shared[0]:
            return "already_subscribed"
        if max(int(pending.get("create_attempts") or 0), int(shared[1] or 0) if shared else 0) >= 12:
            return "create_budget_exhausted"
        pending["create_attempts"] = int(pending.get("create_attempts") or 0) + 1
        pending["permit"] = {"action": action, "media_type": media_type, "tmdb_id": tmdb_id, "ts": _now(), "rules_version": expected_version}
        conn.execute(
            """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
            VALUES(?,?,?,?,1,0,'submitted') ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET
            attempt_count=attempt_count+1,last_try_ts=excluded.last_try_ts""",
            (list_key, subject_id, pref, _now()),
        )
        return None

    try:
        return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)
    except store.SubscriptionNotFoundError:
        return "subscription_deleted"
    except store.SubscriptionConflictError:
        return "generation_changed"
    except (sqlite3.Error, OSError):
        return "state_write_failed"


def blocked_reason(conn, filters, *, chat_id, list_key, subject_id, manual):
    if not bool(getattr(get_settings(), "HOTLIST_AUTO_CREATE_SUBS", True)):
        return "global_auto_off"
    if not manual and read_paused(filters):
        return "paused"
    if not manual and not read_flags(filters)[2]:
        return "auto_off"
    ignored = conn.execute("SELECT 1 FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=? AND subject_id=?", (chat_id, list_key, subject_id)).fetchone()
    return "ignored" if ignored else None


def finish_pending(
    *,
    chat_id: int,
    list_key: str,
    subject_id: str,
    generation: str,
    category: str,
    reason: str,
    terminal: bool = False,
    success: bool = False,
    metadata_attempt: bool = False,
    rules_version: int | None = None,
    prefer_media_type: str | None = None,
    record_status: bool = True,
):
    def mutate(conn, filters):
        row = _pending(filters).get(subject_id)
        if row is None:
            return
        status = _status(filters)
        if record_status:
            if category in COUNTERS:
                status[category] += 1
            status["reason"] = reason
        if success:
            pref = prefer_media_type if prefer_media_type is not None else auto_state_pref(list_key, read_auto_rules(filters))
            conn.execute(
                """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
                VALUES(?,?,?,?,0,1,?) ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET
                last_ok=1,last_reason=excluded.last_reason,next_retry_ts=NULL""",
                (list_key, subject_id, pref, _now(), reason),
            )
            if category == "created_ok":
                status["last_subscription_success"] = max(float(status.get("last_subscription_success") or 0), _now())
        if terminal:
            _pending(filters).pop(subject_id)
        else:
            attempts = int(row.get("metadata_attempts") or 0) + int(metadata_attempt)
            row.update(
                metadata_attempts=attempts,
                reason=reason,
                rules_version=rules_version if rules_version is not None else row["rules_version"],
                rule_fingerprint=rule_fingerprint(filters),
            )
            row["next_retry_ts"] = _now() + min(3600, 60 * 2 ** min(attempts, 6))
            if reason == "create_budget_exhausted":
                row["next_retry_ts"] = None
        _status(filters)

    store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=generation)
