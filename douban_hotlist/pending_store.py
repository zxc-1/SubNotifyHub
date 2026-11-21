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
from .parser_hotlist_ops import _trusted_media_type, _trusted_year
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


def refresh_pending_items(*, chat_id: int, list_key: str, items: list[HotlistItem], expected_generation: str):
    """Merge newly proven fields without changing admission or retry bookkeeping."""
    from .evaluation import evaluate_rules

    def mutate(_conn, filters):
        entries = _pending(filters)
        rules, top_n = read_auto_rules(filters), read_top_n(filters)
        for incoming in items:
            row = entries.get(str(incoming.subject_id))
            if row is None:
                continue
            saved = row["item"]
            before = HotlistItem(**saved)
            before.rank = row.get("admitted_rank")
            old_decision = evaluate_rules(before, rules=rules, fallback_top_n=top_n)
            changed = False
            values = incoming.to_dict()
            values["year"] = _trusted_year(incoming.year)
            values["media_type"] = _trusted_media_type(incoming.media_type)
            for field in ("title", "url", "rating", "cover", "year", "media_type"):
                current = saved.get(field)
                missing = current is None or current == ""
                if field == "year":
                    missing = _trusted_year(current) is None
                elif field == "media_type":
                    missing = _trusted_media_type(current) is None
                if missing and values[field] is not None and values[field] != "":
                    saved[field] = values[field]
                    changed = True
            if not changed:
                continue
            after = HotlistItem(**saved)
            after.rank = row.get("admitted_rank")
            decision = evaluate_rules(after, rules=rules, fallback_top_n=top_n)
            # Rank changes and empty fields are not new evaluation evidence.
            if (
                decision.status == "reject"
                or decision.missing_fields < old_decision.missing_fields
                or before.year != after.year
                or before.media_type != after.media_type
            ):
                row["evidence_pending"] = True
        _status(filters)

    store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def remove_pending(*, chat_id: int, list_key: str, subject_id: str, expected_generation: str | None = None):
    def mutate(conn, filters):
        preserve_pending_permits(conn, filters=filters, list_key=list_key, subject_id=subject_id)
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
    legacy_exhausted = {sid for sid, row in entries.items() if row.get("reason") == "create_budget_exhausted" and int(row.get("create_attempts") or 0) < 12}
    states = store.get_auto_state_bulk(list_key=list_key, subject_ids=legacy_exhausted) if legacy_exhausted else {}
    pref = auto_state_pref(list_key, read_auto_rules(filters))

    def reconsider_budget(row):
        sid = str(row["item"]["subject_id"])
        if sid not in legacy_exhausted:
            return False
        evidence = _decode_permit_evidence((states.get(f"{sid}::{pref}") or {}).get("last_reason"))
        return evidence is None or int(evidence["create_attempts"]) < 12

    return [
        copy.deepcopy(row)
        for row in entries.values()
        if row.get("evidence_pending")
        or reconsider_budget(row)
        or row.get("rules_version") != version
        or (row.get("next_retry_ts") is not None and float(row["next_retry_ts"]) <= ts)
        or row.get("reason") in ("paused", "global_auto_off", "auto_off")
    ]


def shared_success(*, list_key: str, subject_id: str, filters: dict[str, Any]) -> bool:
    pref = auto_state_pref(list_key, read_auto_rules(filters))
    states = store.get_auto_state_bulk(list_key=list_key, subject_ids=[subject_id])
    return bool((states.get(f"{subject_id}::{pref}") or {}).get("last_ok"))


def _decode_permit_evidence(reason):
    try:
        evidence = json.loads(reason)
    except (ValueError, TypeError):
        evidence = None
    if isinstance(evidence, dict) and evidence.get("hotlist_create_permits_version") == 1:
        return evidence
    return None


def _permit_evidence(conn, *, list_key, subject_id, pref, shared):
    """Legacy attempt_count includes metadata failures; only permits prove POSTs."""
    reason = str(shared[2] or "") if shared else ""
    evidence = _decode_permit_evidence(reason)
    if evidence is not None:
        return evidence
    attempts = 0
    for (payload,) in conn.execute("SELECT filters_json FROM douban_hotlist_subscription WHERE list_key=?", (list_key,)):
        filters = json.loads(payload or "{}")
        if auto_state_pref(list_key, read_auto_rules(filters)) == pref:
            row = ((filters.get("_hotlist_state") or {}).get("pending") or {}).get(subject_id) or {}
            attempts += int(row.get("create_attempts") or 0)
    return {
        "hotlist_create_permits_version": 1,
        "create_attempts": attempts,
        "legacy_attempt_count": int(shared[1] or 0) if shared else 0,
        "legacy_reason": reason,
    }


def _save_permit_evidence(conn, *, list_key, subject_id, pref, evidence):
    conn.execute(
        """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
        VALUES(?,?,?,?,0,0,?) ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET last_reason=excluded.last_reason""",
        (list_key, subject_id, pref, _now(), json.dumps(evidence, ensure_ascii=False)),
    )


def preserve_pending_permits(conn, *, filters, list_key, subject_id=None):
    """Transfer proven legacy counts before removing their old identity evidence."""
    entries = _pending(filters)
    rows = entries.items() if subject_id is None else ((subject_id, entries.get(subject_id)),)
    pref = auto_state_pref(list_key, read_auto_rules(filters))
    for sid, row in rows:
        if not row or row.get("permit_ledger_saved") or int(row.get("create_attempts") or 0) <= 0:
            continue
        shared = conn.execute(
            "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (list_key, sid, pref),
        ).fetchone()
        evidence = _permit_evidence(conn, list_key=list_key, subject_id=sid, pref=pref, shared=shared)
        evidence["create_attempts"] = max(int(evidence["create_attempts"]), int(row["create_attempts"]))
        _save_permit_evidence(conn, list_key=list_key, subject_id=sid, pref=pref, evidence=evidence)
        row["permit_ledger_saved"] = True


def authorize_pending(
    *,
    chat_id: int,
    list_key: str,
    subject_id: str,
    expected_generation: str,
    expected_version: int,
    manual: bool,
    action: str,
    media_type: str,
    tmdb_id: int,
    expected_item: dict[str, Any] | None = None,
) -> str | None:
    def mutate(conn, filters):
        metadata = subscription_metadata(filters)
        if metadata["rules_version"] != expected_version:
            return "reevaluate"
        pending = _pending(filters).get(subject_id)
        if pending is None:
            return "pending_missing"
        if expected_item is not None and pending["item"] != expected_item:
            return "reevaluate"
        reason = blocked_reason(conn, filters, chat_id=chat_id, list_key=list_key, subject_id=subject_id, manual=manual)
        if reason:
            return reason
        pref = auto_state_pref(list_key, read_auto_rules(filters))
        shared = conn.execute(
            "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (list_key, subject_id, pref),
        ).fetchone()
        if shared and shared[0]:
            return "already_subscribed"
        evidence = _permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, shared=shared)
        attempts = max(int(pending.get("create_attempts") or 0), int(evidence["create_attempts"]))
        if attempts >= 12:
            evidence["create_attempts"] = attempts
            _save_permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, evidence=evidence)
            return "create_budget_exhausted"
        evidence["create_attempts"] = attempts + 1
        pending["create_attempts"] = int(pending.get("create_attempts") or 0) + 1
        pending["permit_ledger_saved"] = True
        pending["permit"] = {"action": action, "media_type": media_type, "tmdb_id": tmdb_id, "ts": _now(), "rules_version": expected_version}
        conn.execute(
            """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
            VALUES(?,?,?,?,1,0,?) ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET
            attempt_count=attempt_count+1,last_try_ts=excluded.last_try_ts,last_reason=excluded.last_reason""",
            (list_key, subject_id, pref, _now(), json.dumps(evidence, ensure_ascii=False)),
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
        preserve_pending_permits(conn, filters=filters, list_key=list_key, subject_id=subject_id)
        status = _status(filters)
        if record_status:
            if category in COUNTERS:
                status[category] += 1
            status["reason"] = reason
        if success:
            pref = prefer_media_type if prefer_media_type is not None else auto_state_pref(list_key, read_auto_rules(filters))
            shared = conn.execute(
                "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
                (list_key, subject_id, pref),
            ).fetchone()
            evidence = _permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, shared=shared)
            evidence["reason"] = reason
            conn.execute(
                """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
                VALUES(?,?,?,?,0,1,?) ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET
                last_ok=1,last_reason=excluded.last_reason,next_retry_ts=NULL""",
                (list_key, subject_id, pref, _now(), json.dumps(evidence, ensure_ascii=False)),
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
