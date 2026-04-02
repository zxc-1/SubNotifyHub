from __future__ import annotations

import json
from typing import Dict, Iterable, Optional

from .models import HotlistItem
from .store_shared import _db, _now, biz, init_db


def get_snapshot(list_key: str) -> Optional[Dict[str, object]]:
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return None

    def _r(c):
        return c.execute(
            """
            SELECT list_key, list_title, last_success_ts, last_items_json, last_hash, last_error_ts, last_error_reason, last_error_detail
            FROM douban_hotlist_snapshot WHERE list_key=? LIMIT 1
            """,
            (lk,),
        ).fetchone()

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None

    try:
        items = json.loads(row[3] or "[]")
        if not isinstance(items, list):
            items = []
    except (ValueError, TypeError, json.JSONDecodeError) as e:
        biz.detail("快照项目解析失败，使用空列表", list_key=lk, 错误=type(e).__name__)
        items = []

    return {
        "list_key": str(row[0] or ""),
        "list_title": str(row[1] or ""),
        "last_success_ts": float(row[2] or 0.0),
        "last_items": items,
        "last_hash": str(row[4] or ""),
        "last_error_ts": float(row[5] or 0.0),
        "last_error_reason": str(row[6] or ""),
        "last_error_detail": str(row[7] or ""),
    }


def update_snapshot_success(*, list_key: str, list_title: str, items: Iterable[HotlistItem], items_hash: str) -> None:
    """Update snapshot on successful fetch."""
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return
    ts = _now()
    item_list = [item.to_dict() for item in list(items or [])]
    if not item_list:
        biz.warn(
            "热榜快照将被空列表覆盖：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            stage="hotlist_snapshot",
            list_key=lk,
            原因="empty_overwrite",
        )
    item_json = json.dumps(item_list, ensure_ascii=False, separators=(",", ":"))

    def _w(c):
        c.execute(
            """
            INSERT INTO douban_hotlist_snapshot(
                list_key, list_title, last_success_ts, last_items_json,
                last_hash, last_error_ts, last_error_reason, last_error_detail
            )
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(list_key) DO UPDATE SET
                list_title=excluded.list_title,
                last_success_ts=excluded.last_success_ts,
                last_items_json=excluded.last_items_json,
                last_hash=excluded.last_hash,
                last_error_ts=NULL,
                last_error_reason='',
                last_error_detail=''
            """,
            (lk, str(list_title or ""), ts, item_json, str(items_hash or ""), None, "", ""),
        )

    _db._with_retry(_w, retries=2)


def update_snapshot_error(*, list_key: str, reason: str, detail: str = "") -> None:
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return
    ts = _now()

    def _w(c):
        c.execute(
            """
            INSERT INTO douban_hotlist_snapshot(
                list_key, list_title, last_success_ts, last_items_json,
                last_hash, last_error_ts, last_error_reason, last_error_detail
            )
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(list_key) DO UPDATE SET
                last_error_ts=excluded.last_error_ts,
                last_error_reason=excluded.last_error_reason,
                last_error_detail=excluded.last_error_detail
            """,
            (lk, "", 0.0, "[]", "", ts, str(reason or ""), str(detail or "")),
        )

    _db._with_retry(_w, retries=2)
