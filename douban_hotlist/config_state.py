"""Shared configuration state, public projections and bounded poll windows."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
from uuid import uuid4

from .config_validation import SYSTEM_FIELDS

CONFIG_WRITE_ERRORS = (ValueError, LookupError, OSError, sqlite3.Error)
PUBLIC_STATUS_FIELDS = {
    "fetched",
    "already_subscribed",
    "rule_rejected",
    "metadata_pending",
    "created_ok",
    "created_fail",
    "last_subscription_success",
    "next_retry_ts",
    "reason",
    "pending_count",
}


class SubscriptionNotFoundError(LookupError):
    """The subscription disappeared before this operation."""


class SubscriptionConflictError(ValueError):
    """The subscription configuration or generation changed."""


def decode_filters(raw: Any) -> dict[str, Any]:
    filters = json.loads(raw or "{}")
    if not isinstance(filters, dict):
        raise ValueError("subscription filters_json 必须是对象")
    return filters


def ensure_state(filters: dict[str, Any], *, generation: str | None = None) -> dict[str, Any]:
    state = filters.setdefault("_hotlist_state", {})
    if not isinstance(state, dict):
        raise ValueError("subscription _hotlist_state 必须是对象")
    state.setdefault("version", 0)
    state.setdefault("generation", generation or uuid4().hex)
    return state


def subscription_metadata(filters: dict[str, Any], *, legacy_generation: str = "") -> dict[str, Any]:
    state = filters.get("_hotlist_state") or {}
    return {"rules_version": int(state.get("version") or 0), "generation": str(state.get("generation") or legacy_generation)}


def public_subscription(sub: dict[str, Any]) -> dict[str, Any]:
    from .rules import read_backfill_cursor, read_paused

    filters = dict(sub.get("filters") or {})
    metadata = subscription_metadata(filters, legacy_generation=str(sub.get("generation") or ""))
    state = filters.get("_hotlist_state") or {}
    cursor = read_backfill_cursor(filters)
    for field in SYSTEM_FIELDS:
        filters.pop(field, None)
    raw_status = state.get("status") or {}
    status = {key: value for key, value in raw_status.items() if key in PUBLIC_STATUS_FIELDS} if isinstance(raw_status, dict) else {}
    pending = state.get("pending") or {}
    if isinstance(pending, dict):
        status.setdefault("pending_count", len(pending))
        due = [item.get("next_retry_ts") for item in pending.values() if isinstance(item, dict) and isinstance(item.get("next_retry_ts"), (int, float))]
        if due:
            status.setdefault("next_retry_ts", min(due))
    return {**sub, **metadata, "filters": filters, "backfill_cursor": cursor, "paused": read_paused(filters), "status": status}


def _positive_int(value: Any, default: int | None = None) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if parsed > 0 else default


def effective_top_n(filters: dict[str, Any]) -> int | None:
    rules = filters.get("auto_rules")
    if isinstance(rules, dict) and "auto_top_n" in rules:
        return _positive_int(rules["auto_top_n"])
    return _positive_int(filters.get("top_n"))


def effective_scan_count(filters: dict[str, Any]) -> int:
    return min(100, max(_positive_int(filters.get("page_size"), 20) or 20, effective_top_n(filters) or 0))
