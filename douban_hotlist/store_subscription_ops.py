from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any, Dict, Optional, TypeVar

from .config_state import SubscriptionConflictError, SubscriptionNotFoundError, decode_filters, ensure_state, subscription_metadata
from .config_validation import SYSTEM_FIELDS, validate_user_filters
from .store_shared import _db, _now, biz, init_db
from .utils import canonical_list_url, extract_list_key, normalize_mode

T = TypeVar("T")


def _normalize_lookup_key(value: str) -> str:
    raw = str(value or "").strip()
    return extract_list_key(raw) or raw


def _normalize_identity(list_key: str, list_url: Optional[str] = None) -> tuple[str, str]:
    raw_key = str(list_key or "").strip()
    raw_url = str(list_url or "").strip()
    key = extract_list_key(raw_key) or extract_list_key(raw_url) or raw_key
    url = canonical_list_url(key) or raw_url
    return key, url


def _legacy_generation(chat_id: int, list_key: str, created_ts: Any) -> str:
    return f"legacy:{chat_id}:{list_key}:{created_ts}"


def _load_locked(c, *, chat_id: int, list_key: str):
    c.execute("BEGIN IMMEDIATE")
    row = c.execute(
        "SELECT filters_json, created_ts, mode FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=? LIMIT 1",
        (int(chat_id), list_key),
    ).fetchone()
    if not row:
        raise SubscriptionNotFoundError("订阅不存在，可能已被删除")
    filters = decode_filters(row[0])
    ensure_state(filters, generation=_legacy_generation(chat_id, list_key, row[1]))
    return filters, row


def _check_expected(filters, expected_version, expected_generation):
    metadata = subscription_metadata(filters)
    if expected_version is not None and (
        isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version != metadata["rules_version"]
    ):
        raise SubscriptionConflictError("规则已更新，请刷新后重试")
    if expected_generation is not None and expected_generation != metadata["generation"]:
        raise SubscriptionConflictError("订阅已重新创建，请刷新后重试")


def _save_filters(c, *, chat_id: int, list_key: str, filters: dict[str, Any]) -> None:
    cursor = c.execute(
        "UPDATE douban_hotlist_subscription SET filters_json=?, updated_ts=? WHERE chat_id=? AND list_key=?",
        (json.dumps(filters, ensure_ascii=False, separators=(",", ":"), allow_nan=False), _now(), int(chat_id), list_key),
    )
    if cursor.rowcount != 1:
        raise SubscriptionNotFoundError("订阅不存在，可能已被删除")


def mutate_subscription_filters(
    *,
    chat_id: int,
    list_key: str,
    mutator: Callable[[sqlite3.Connection, dict[str, Any]], T],
    expected_version: int | None = None,
    expected_generation: str | None = None,
) -> T:
    """Run an internal read/modify/write on one locked connection; never cross await.

    The callback may update pending, baseline or permit state and use the same
    connection for related rows. System mutations preserve the rules version.
    Exceptions roll back through the connection-pool context manager.
    """
    init_db()
    lk = _normalize_lookup_key(list_key)

    def work(c):
        filters, _row = _load_locked(c, chat_id=chat_id, list_key=lk)
        _check_expected(filters, expected_version, expected_generation)
        original = subscription_metadata(filters)
        result = mutator(c, filters)
        state = ensure_state(filters)
        state.update(version=original["rules_version"], generation=original["generation"])
        _save_filters(c, chat_id=chat_id, list_key=lk, filters=filters)
        return result

    return _db._with_retry(work, retries=2)


def patch_subscription_system_filters(*, chat_id: int, list_key: str, patch: Dict[str, Any], expected_generation: str | None = None) -> int:
    def mutate(_connection, filters):
        _merge_filters(filters, patch)
        return subscription_metadata(filters)["rules_version"]

    return mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=expected_generation)


def _merge_filters(filters: dict[str, Any], patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if value is None:
            filters.pop(key, None)
        else:
            filters[key] = value


def _apply_user_filters(filters: dict[str, Any], patch: dict[str, Any]) -> None:
    _merge_filters(filters, patch)
    if "auto_rules" in patch:
        filters.pop("top_n", None)


def _remember_legacy_window(filters):
    from .rules import read_page_size, read_sub_policy

    if "baseline_coverage" not in filters and filters.get("baseline_ready", True) and read_sub_policy(filters) == "new_only":
        filters["baseline_coverage"] = read_page_size(filters)


def _preserve_pending_permits(conn, filters, list_key):
    from .pending_store import preserve_pending_permits

    preserve_pending_permits(conn, filters=filters, list_key=list_key)


def _check_legacy_rule_fields(filters: dict[str, Any], patch: dict[str, Any]) -> None:
    rules = patch.get("auto_rules") or {}
    old_rules = filters.get("auto_rules") or {}
    if "region" in rules and ("region" not in old_rules or rules["region"] != old_rules["region"]):
        raise ValueError("region 仅兼容旧数据展示，不参与筛选，请使用有效规则字段")


def create_subscription(
    *,
    chat_id: int,
    list_key: str,
    list_url: str | None = None,
    mode: str = "incremental",
    filters: Dict[str, Any] | None = None,
    system_filters: Dict[str, Any] | None = None,
) -> bool:
    """Initialize one new subscription and its first-round state atomically."""
    init_db()
    lk, lu = _normalize_identity(list_key, list_url)
    if not lk:
        raise ValueError("missing list_key")
    initial = {}
    _check_legacy_rule_fields(initial, filters or {})
    _apply_user_filters(initial, validate_user_filters(filters or {}))
    _merge_filters(initial, system_filters or {})
    ensure_state(initial)

    def work(c):
        c.execute("BEGIN IMMEDIATE")
        ts = _now()
        cursor = c.execute(
            """INSERT INTO douban_hotlist_subscription(chat_id,list_key,list_url,mode,filters_json,created_ts,updated_ts)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(chat_id,list_key) DO NOTHING""",
            (int(chat_id), lk, lu, normalize_mode(mode), json.dumps(initial, ensure_ascii=False, allow_nan=False), ts, ts),
        )
        return cursor.rowcount == 1

    return bool(_db._with_retry(work, retries=2))


def upsert_subscription(
    *,
    chat_id: int,
    list_key: str,
    list_url: Optional[str] = None,
    mode: str = "incremental",
    filters: Optional[Dict[str, Any]] = None,
    expected_version: int | None = None,
    expected_generation: str | None = None,
) -> None:
    """None preserves filters; {} clears user configuration while preserving state."""
    init_db()
    lk, lu = _normalize_identity(list_key, list_url)
    if not lk:
        raise ValueError("missing list_key")
    normalized = validate_user_filters(filters) if filters is not None else None
    m = normalize_mode(mode)

    def work(c):
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT filters_json, created_ts, mode FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=?", (int(chat_id), lk)).fetchone()
        current = decode_filters(row[0]) if row else {}
        state = ensure_state(current, generation=_legacy_generation(chat_id, lk, row[1]) if row else None)
        _check_expected(current, expected_version, expected_generation)
        _preserve_pending_permits(c, current, lk)
        if row and normalized is not None:
            _remember_legacy_window(current)
        previous = json.dumps(current, sort_keys=True)
        if normalized is not None:
            _check_legacy_rule_fields(current, normalized)
            for key in list(current):
                if key not in SYSTEM_FIELDS:
                    current.pop(key)
            _apply_user_filters(current, normalized)
        if row and (previous != json.dumps(current, sort_keys=True) or row[2] != m):
            state["version"] += 1
        ts = _now()
        c.execute(
            """INSERT INTO douban_hotlist_subscription(chat_id,list_key,list_url,mode,filters_json,created_ts,updated_ts)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(chat_id,list_key) DO UPDATE SET
               list_url=excluded.list_url,mode=excluded.mode,filters_json=excluded.filters_json,updated_ts=excluded.updated_ts""",
            (int(chat_id), lk, lu, m, json.dumps(current, ensure_ascii=False, allow_nan=False), ts, ts),
        )

    _db._with_retry(work, retries=2)


def patch_subscription_filters(
    *, chat_id: int, list_key: str, patch: Dict[str, Any], expected_version: int | None = None, expected_generation: str | None = None
) -> int:
    """Apply one validated user patch with compare-and-swap, preserving internal state."""
    normalized = validate_user_filters(patch)
    init_db()
    lk = _normalize_lookup_key(list_key)

    def work(c):
        filters, _row = _load_locked(c, chat_id=chat_id, list_key=lk)
        _check_expected(filters, expected_version, expected_generation)
        _check_legacy_rule_fields(filters, normalized)
        _preserve_pending_permits(c, filters, lk)
        _remember_legacy_window(filters)
        previous = json.dumps(filters, sort_keys=True)
        _apply_user_filters(filters, normalized)
        state = ensure_state(filters)
        if previous != json.dumps(filters, sort_keys=True):
            state["version"] += 1
        _save_filters(c, chat_id=chat_id, list_key=lk, filters=filters)
        return int(state["version"])

    return _db._with_retry(work, retries=2)


def delete_subscription(*, chat_id: int, list_key: str, cleanup: bool = True) -> None:
    """Delete a subscription.

    If cleanup is True (default), also delete related ignore/seen rows.
    If after deletion the list_key has no subscribers, its snapshot is removed too.
    """
    init_db()
    lk = _normalize_lookup_key(list_key)
    if not lk:
        return

    def _w(c):
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT filters_json FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=?", (int(chat_id), lk)).fetchone()
        if row:
            _preserve_pending_permits(c, decode_filters(row[0]), lk)
        if cleanup:
            c.execute("DELETE FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=?", (int(chat_id), lk))
            c.execute("DELETE FROM douban_hotlist_seen WHERE chat_id=? AND list_key=?", (int(chat_id), lk))
        c.execute("DELETE FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=?", (int(chat_id), lk))

        try:
            row = c.execute(
                "SELECT COUNT(1) FROM douban_hotlist_subscription WHERE list_key=? LIMIT 1",
                (lk,),
            ).fetchone()
            if (not row) or int(row[0] or 0) <= 0:
                c.execute("DELETE FROM douban_hotlist_snapshot WHERE list_key=?", (lk,))
        except (ValueError, TypeError, IndexError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：快照清理失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                list_key=lk,
                错误=type(e).__name__,
            )

    _db._with_retry(_w, retries=2)


def get_subscription(*, chat_id: int, list_key: str) -> Optional[Dict[str, Any]]:
    init_db()
    lk = _normalize_lookup_key(list_key)
    if not lk:
        return None

    def _r(c):
        return c.execute(
            """
            SELECT chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts
            FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=? LIMIT 1
            """,
            (int(chat_id), lk),
        ).fetchone()

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None

    try:
        filters = json.loads(row[4] or "{}")
        if not isinstance(filters, dict):
            filters = {}
    except (ValueError, TypeError, json.JSONDecodeError) as e:
        biz.detail("订阅过滤器解析失败，使用空字典", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
        filters = {}

    return {
        "chat_id": int(row[0] or 0),
        "list_key": row[1],
        "list_url": row[2],
        "mode": row[3] or "incremental",
        "filters": filters,
        **subscription_metadata(filters, legacy_generation=_legacy_generation(int(row[0]), str(row[1]), row[5] if len(row) > 5 else "")),
        "created_ts": float(row[5] or 0),
        "updated_ts": float(row[6] or 0),
    }


def list_subscriptions(*, chat_id: Optional[int] = None) -> list[Dict[str, Any]]:
    init_db()

    def _r(c):
        if chat_id is None:
            return c.execute(
                """
                SELECT chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts
                FROM douban_hotlist_subscription
                ORDER BY updated_ts DESC
                """
            ).fetchall()
        return c.execute(
            """
            SELECT chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts
            FROM douban_hotlist_subscription WHERE chat_id=?
            ORDER BY updated_ts DESC
            """,
            (int(chat_id),),
        ).fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    out: list[Dict[str, Any]] = []
    for row in rows:
        try:
            filters = json.loads(row[4] or "{}")
            if not isinstance(filters, dict):
                filters = {}
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            biz.detail("订阅列表过滤器解析失败，使用空字典", 错误=type(e).__name__)
            filters = {}
        out.append(
            {
                "chat_id": int(row[0] or 0),
                "list_key": row[1],
                "list_url": row[2],
                "mode": row[3] or "incremental",
                "filters": filters,
                **subscription_metadata(filters, legacy_generation=_legacy_generation(int(row[0]), str(row[1]), row[5] if len(row) > 5 else "")),
                "created_ts": float(row[5] or 0),
                "updated_ts": float(row[6] or 0),
            }
        )
    return out


def list_distinct_list_keys() -> list[str]:
    init_db()

    def _r(c):
        return c.execute(
            """
            SELECT DISTINCT list_key FROM douban_hotlist_subscription
            ORDER BY list_key ASC
            """
        ).fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    return [str(r[0]) for r in rows if r and r[0]]


def list_subscribers(list_key: str) -> list[Dict[str, Any]]:
    init_db()
    lk = _normalize_lookup_key(list_key)
    if not lk:
        return []

    def _r(c):
        return c.execute(
            """
            SELECT chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts
            FROM douban_hotlist_subscription WHERE list_key=?
            """,
            (lk,),
        ).fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    out: list[Dict[str, Any]] = []
    for row in rows:
        try:
            filters = json.loads(row[4] or "{}")
            if not isinstance(filters, dict):
                filters = {}
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            biz.detail("订阅者过滤器解析失败，使用空字典", list_key=lk, 错误=type(e).__name__)
            filters = {}
        out.append(
            {
                "chat_id": int(row[0] or 0),
                "list_key": str(row[1] or ""),
                "list_url": str(row[2] or ""),
                "mode": str(row[3] or "incremental"),
                "filters": filters,
                **subscription_metadata(filters, legacy_generation=_legacy_generation(int(row[0]), str(row[1]), row[5] if len(row) > 5 else "")),
            }
        )
    return out
