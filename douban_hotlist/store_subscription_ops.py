from __future__ import annotations

import json
from typing import Any, Dict, Optional

from .store_shared import _db, _now, biz, init_db
from .utils import canonical_list_url, extract_list_key, normalize_mode


def _normalize_lookup_key(value: str) -> str:
    raw = str(value or "").strip()
    return extract_list_key(raw) or raw


def _normalize_identity(list_key: str, list_url: Optional[str] = None) -> tuple[str, str]:
    raw_key = str(list_key or "").strip()
    raw_url = str(list_url or "").strip()
    key = extract_list_key(raw_key) or extract_list_key(raw_url) or raw_key
    url = canonical_list_url(key) or raw_url
    return key, url


def upsert_subscription(
    *,
    chat_id: int,
    list_key: str,
    list_url: Optional[str] = None,
    mode: str = "incremental",
    filters: Optional[Dict[str, Any]] = None,
) -> None:
    """Insert/update subscription.

    NOTE: `filters=None` means **preserve existing filters** (so UI toggles aren't wiped when switching mode).
    Use `filters={}` to explicitly clear filters.
    """
    init_db()
    lk, lu = _normalize_identity(list_key, list_url)
    if not lk:
        return
    m = normalize_mode(mode)

    eff_filters: Dict[str, Any]
    if filters is None:
        try:
            row = _db._with_retry(
                lambda c: c.execute(
                    "SELECT filters_json FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=? LIMIT 1",
                    (int(chat_id), lk),
                ).fetchone(),
                retries=2,
            )
            if row and row[0]:
                eff_filters = json.loads(row[0]) if isinstance(row[0], str) else {}
                if not isinstance(eff_filters, dict):
                    eff_filters = {}
            else:
                eff_filters = {}
        except (ValueError, TypeError, json.JSONDecodeError, AttributeError) as e:
            biz.detail("过滤器读取失败，使用空字典", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
            eff_filters = {}
    else:
        eff_filters = dict(filters or {})

    fj = json.dumps(eff_filters, ensure_ascii=False, separators=(",", ":"))
    ts = _now()

    def _w(c):
        c.execute(
            """
            INSERT INTO douban_hotlist_subscription(chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(chat_id, list_key) DO UPDATE SET
                list_url=excluded.list_url,
                mode=excluded.mode,
                filters_json=excluded.filters_json,
                updated_ts=excluded.updated_ts
            """,
            (int(chat_id), lk, lu, m, fj, ts, ts),
        )

    _db._with_retry(_w, retries=2)


def patch_subscription_filters(*, chat_id: int, list_key: str, patch: Dict[str, Any]) -> None:
    """Merge a patch dict into existing filters_json."""
    init_db()
    lk = _normalize_lookup_key(list_key)
    if not lk:
        return

    def _rw(c):
        row = c.execute(
            "SELECT filters_json FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=? LIMIT 1",
            (int(chat_id), lk),
        ).fetchone()
        cur: Dict[str, Any] = {}
        try:
            if row and row[0]:
                cur = json.loads(row[0] or "{}")
            if not isinstance(cur, dict):
                cur = {}
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            biz.detail("当前过滤器解析失败，使用空字典", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
            cur = {}

        for k, v in (patch or {}).items():
            if v is None:
                cur.pop(str(k), None)
            else:
                cur[str(k)] = v

        fj = json.dumps(cur, ensure_ascii=False, separators=(",", ":"))
        ts = _now()
        c.execute(
            "UPDATE douban_hotlist_subscription SET filters_json=?, updated_ts=? WHERE chat_id=? AND list_key=?",
            (fj, ts, int(chat_id), lk),
        )

    _db._with_retry(_rw, retries=2)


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
            SELECT chat_id, list_key, list_url, mode, filters_json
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
            }
        )
    return out
