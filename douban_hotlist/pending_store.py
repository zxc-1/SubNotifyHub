"""每订阅待办：在配置同一 SQLite 写事务内逐项修改。"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from settings.runtime import get_settings

from . import store
from .config_state import ensure_state, subscription_metadata
from .instance_state import decode_permits, legacy_pending_attempts, pending_attempts, permit_attempts, subscription_instance_key
from .instance_state import shared_success as instance_shared_success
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
    return [
        copy.deepcopy(row)
        for row in entries.values()
        if row.get("evidence_pending")
        or (row.get("reason") == "create_budget_exhausted" and row.get("next_retry_ts") is None)
        or (row.get("instance_key") is not None and row["instance_key"] != subscription_instance_key())
        or row.get("rules_version") != version
        or (row.get("next_retry_ts") is not None and float(row["next_retry_ts"]) <= ts)
        or row.get("reason") in ("paused", "global_auto_off", "auto_off")
    ]


def shared_success(*, list_key: str, subject_id: str, filters: dict[str, Any]) -> bool:
    pref = auto_state_pref(list_key, read_auto_rules(filters))
    states = store.get_auto_state_bulk(list_key=list_key, subject_ids=[subject_id])
    return bool((states.get(f"{subject_id}::{pref}") or {}).get("last_ok"))


_decode_permit_evidence = decode_permits


def _permit_evidence(conn, *, list_key, subject_id, pref, shared):
    """Legacy attempt_count includes metadata failures; only permits prove POSTs."""
    reason = str(shared[2] or "") if shared else ""
    evidence = _decode_permit_evidence(reason)
    if evidence is not None and "instances" in evidence:
        return evidence
    attempts = int(evidence.get("create_attempts") or 0) if evidence else 0
    instances = {}
    pending_legacy = 0
    for (payload,) in conn.execute("SELECT filters_json FROM douban_hotlist_subscription WHERE list_key=?", (list_key,)):
        filters = json.loads(payload or "{}")
        if auto_state_pref(list_key, read_auto_rules(filters)) == pref:
            row = ((filters.get("_hotlist_state") or {}).get("pending") or {}).get(subject_id) or {}
            pending_legacy += legacy_pending_attempts(row)
            for key, count in (row.get("instance_attempts") or {}).items():
                scoped = instances.setdefault(key, {"create_attempts": 0})
                scoped["create_attempts"] += int(count)
    attempts = max(attempts, pending_legacy)
    return {
        **(evidence or {}),
        "hotlist_create_permits_version": 1,
        "create_attempts": attempts + sum(row["create_attempts"] for row in instances.values()),
        "legacy_create_attempts": attempts,
        "legacy_last_ok": bool(shared and shared[0]),
        "instances": instances,
        "legacy_attempt_count": evidence.get("legacy_attempt_count", 0) if evidence else int(shared[1] or 0) if shared else 0,
        "legacy_reason": evidence.get("legacy_reason", "") if evidence else reason,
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


def creation_budget_exhausted(*, chat_id, list_key, subject_id, generation):
    def read(conn, filters):
        row = _pending(filters).get(subject_id) or {}
        pref = auto_state_pref(list_key, read_auto_rules(filters))
        shared = conn.execute(
            "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (list_key, subject_id, pref),
        ).fetchone()
        evidence = _permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, shared=shared)
        exhausted = max(pending_attempts(row), permit_attempts(evidence)) >= 12
        if exhausted:
            _save_permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, evidence=evidence)
        return exhausted

    return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=read, expected_generation=generation)


def reconciliation_permit(*, chat_id, list_key, subject_id, generation):
    def read(conn, filters):
        row = _pending(filters).get(subject_id) or {}
        pref = auto_state_pref(list_key, read_auto_rules(filters))
        shared = conn.execute(
            "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
            (list_key, subject_id, pref),
        ).fetchone()
        evidence = _permit_evidence(conn, list_key=list_key, subject_id=subject_id, pref=pref, shared=shared)
        instance = subscription_instance_key()
        scoped = evidence["instances"].get(instance) or {}
        permit = scoped.get("permit") or row.get("permit") or {}
        if not isinstance(permit, dict):
            return None
        media_type, tmdb_id = permit.get("media_type"), permit.get("tmdb_id")
        if media_type not in {"movie", "tv"} or type(tmdb_id) is not int or tmdb_id <= 0:
            return None
        if not instance.startswith("native:") and "target_version" not in permit and "instance_key" not in permit and permit.get("action") == "create":
            # Legacy creates kept no season or endpoint. Only a film or all-season
            # subscription on the current remote proves coverage for every possible request.
            return {"instance_key": instance, "media_type": media_type, "tmdb_id": tmdb_id, "selected_seasons": []}
        if permit.get("target_version") != 1 or permit.get("instance_key") != instance:
            return None
        seasons = permit.get("selected_seasons")
        if not isinstance(seasons, list) or any(type(value) is not int or value < 0 for value in seasons):
            return None
        return copy.deepcopy(permit)

    return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=read, expected_generation=generation)


def authorize_pending(**kwargs: Any) -> str | None:
    reason, _ = reserve_pending(**kwargs)
    return reason


@dataclass(frozen=True)
class _Reservation:
    chat_id: int
    list_key: str
    subject_id: str
    expected_version: int
    manual: bool
    action: str
    media_type: str
    tmdb_id: int
    expected_item: dict[str, Any] | None
    target: dict[str, Any] | None
    replay_matches: Callable[[dict], bool] | None


def reserve_pending(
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
    target: dict[str, Any] | None = None,
    replay_matches: Callable[[dict], bool] | None = None,
) -> tuple[str | None, dict | None]:
    request = _Reservation(chat_id, list_key, subject_id, expected_version, manual, action, media_type, tmdb_id, expected_item, target, replay_matches)

    def mutate(conn, filters):
        return _reserve_in(conn, filters, request)

    try:
        return store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)
    except store.SubscriptionNotFoundError:
        return "subscription_deleted", None
    except store.SubscriptionConflictError:
        return "generation_changed", None
    except (sqlite3.Error, OSError):
        return "state_write_failed", None


def _reserve_in(conn, filters, request: _Reservation) -> tuple[str | None, dict | None]:
    reason, pending = _reservation_precheck(conn, filters, request)
    if reason:
        return reason, None
    pref = auto_state_pref(request.list_key, read_auto_rules(filters))
    shared = conn.execute(
        "SELECT last_ok,attempt_count,last_reason FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=?",
        (request.list_key, request.subject_id, pref),
    ).fetchone()
    if shared and instance_shared_success({"last_ok": shared[0], "last_reason": shared[2]}):
        return "already_subscribed", None
    evidence = _permit_evidence(conn, list_key=request.list_key, subject_id=request.subject_id, pref=pref, shared=shared)
    instance = subscription_instance_key()
    scoped = evidence["instances"].setdefault(instance, {"create_attempts": 0})
    if request.replay_matches is not None:
        reason, permit = _native_replay(pending, scoped, instance, request)
        if reason:
            return reason, permit
    return _record_attempt(conn, pending, evidence, scoped, instance=instance, pref=pref, request=request)


def _reservation_precheck(conn, filters, request: _Reservation) -> tuple[str | None, dict | None]:
    if subscription_metadata(filters)["rules_version"] != request.expected_version:
        return "reevaluate", None
    pending = _pending(filters).get(request.subject_id)
    if pending is None:
        return "pending_missing", None
    if request.expected_item is not None and pending["item"] != request.expected_item:
        return "reevaluate", None
    reason = blocked_reason(conn, filters, chat_id=request.chat_id, list_key=request.list_key, subject_id=request.subject_id, manual=request.manual)
    return (reason, None) if reason else (None, pending)


def _native_replay(pending: dict, scoped: dict, instance: str, request: _Reservation) -> tuple[str | None, dict | None]:
    """A native retry reuses its recorded permit; anything else needs a fresh, bound target."""
    target = request.target
    if not instance.startswith("native:") or target is None or target.get("instance_key") != instance:
        return "instance_changed", None
    for previous in (pending.get("permit"), scoped.get("permit")):
        if isinstance(previous, dict) and request.replay_matches(previous):
            return "native_replay", copy.deepcopy(previous)
    if not target.get("command_key"):
        return "native_target_required", None
    return None, None


def _record_attempt(conn, pending: dict, evidence: dict, scoped: dict, *, instance: str, pref: str, request: _Reservation) -> tuple[str | None, dict | None]:
    attempts = max(pending_attempts(pending, instance), permit_attempts(evidence, instance))
    legacy_attempts = 0 if instance.startswith("native:") else int(evidence["legacy_create_attempts"])
    if attempts >= 12:
        scoped["create_attempts"] = max(int(scoped["create_attempts"]), attempts - legacy_attempts)
        _save_permit_evidence(conn, list_key=request.list_key, subject_id=request.subject_id, pref=pref, evidence=evidence)
        return "create_budget_exhausted", None
    if "attempt_count" in scoped:
        scoped["attempt_count"] += 1
    scoped["create_attempts"] = attempts - legacy_attempts + 1
    scoped["last_try_ts"] = _now()
    evidence["create_attempts"] = int(evidence["legacy_create_attempts"]) + sum(int(row["create_attempts"]) for row in evidence["instances"].values())
    pending["legacy_create_attempts"] = legacy_pending_attempts(pending)
    counts = pending.setdefault("instance_attempts", {})
    counts[instance] = int(counts.get(instance) or 0) + 1
    pending["instance_key"] = instance
    pending["create_attempts"] = int(pending.get("create_attempts") or 0) + 1
    pending["permit_ledger_saved"] = True
    pending["permit"] = {
        **(request.target or {}),
        "action": request.action,
        "media_type": request.media_type,
        "tmdb_id": request.tmdb_id,
        "instance_key": instance,
        "ts": _now(),
        "rules_version": request.expected_version,
    }
    scoped["permit"] = copy.deepcopy(pending["permit"])
    conn.execute(
        """INSERT INTO douban_hotlist_auto_state_v2(list_key,subject_id,prefer_media_type,last_try_ts,attempt_count,last_ok,last_reason)
        VALUES(?,?,?,?,1,0,?) ON CONFLICT(list_key,subject_id,prefer_media_type) DO UPDATE SET
        attempt_count=attempt_count+1,last_try_ts=excluded.last_try_ts,last_reason=excluded.last_reason""",
        (request.list_key, request.subject_id, pref, _now(), json.dumps(evidence, ensure_ascii=False)),
    )
    return None, copy.deepcopy(pending["permit"])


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
    expected_item: dict[str, Any] | None = None,
    prefer_media_type: str | None = None,
    record_status: bool = True,
):
    def mutate(conn, filters):
        row = _pending(filters).get(subject_id)
        if row is None:
            return
        if expected_item is not None and row["item"] != expected_item:
            raise store.SubscriptionConflictError("待办资料已更新")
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
            evidence["instances"].setdefault(subscription_instance_key(), {"create_attempts": 0}).update(last_ok=True, next_retry_ts=None)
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
            row["instance_key"] = subscription_instance_key()
        _status(filters)

    store.mutate_subscription_filters(
        chat_id=chat_id,
        list_key=list_key,
        mutator=mutate,
        expected_generation=generation,
        expected_version=rules_version if expected_item is not None else None,
    )
