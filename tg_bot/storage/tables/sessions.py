from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from core.suppress import safe_hash8

from .. import db as _db
from ..schema import init_db

biz = get_biz_logger(__name__)


def upsert_session(
    *,
    scope: str,
    token: str,
    chat_id: int,
    user_id: int,
    message_id: int,
    data: Dict[str, Any],
    ttl_sec: int,
    sliding: bool,
    created_ts: float,
    touched_ts: float,
    exp_ts: float,
) -> None:
    init_db()
    payload = json.dumps(data or {}, ensure_ascii=False, separators=(",", ":"))

    def _w(c):
        c.execute(
            """
            INSERT OR REPLACE INTO tg_session(
                scope, token, chat_id, user_id, message_id, data_json,
                ttl_sec, sliding, created_ts, touched_ts, exp_ts
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                str(scope),
                str(token),
                int(chat_id),
                int(user_id),
                int(message_id),
                payload,
                int(ttl_sec),
                1 if sliding else 0,
                float(created_ts),
                float(touched_ts),
                float(exp_ts),
            ),
        )

    _db._with_retry(_w)


def get_session(scope: str, token: str) -> Optional[Dict[str, Any]]:
    init_db()

    def _r(c):
        row = c.execute(
            """
            SELECT scope, token, chat_id, user_id, message_id, data_json, ttl_sec, sliding, created_ts, touched_ts, exp_ts
            FROM tg_session
            WHERE scope=? AND token=?
            LIMIT 1
            """,
            (str(scope), str(token)),
        ).fetchone()
        return row

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None
    try:
        data = json.loads(row[5] or "{}")
        if not isinstance(data, dict):
            data = {}
    except (json.JSONDecodeError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]会话数据解析失败：无法解析会话的 JSON 数据。"
            "可能原因：JSON 格式错误、数据损坏、或数据类型不匹配。"
            "影响：将使用空字典作为会话数据,会话状态将丢失",
            scope=scope,
            token_hash=safe_hash8(token),
            error=str(e),
            exc_info=True,
        )
        data = {}
    return {
        "scope": row[0],
        "token": row[1],
        "chat_id": int(row[2] or 0),
        "user_id": int(row[3] or 0),
        "message_id": int(row[4] or 0),
        "data": data,
        "ttl_sec": int(row[6] or 0),
        "sliding": bool(int(row[7] or 0)),
        "created_ts": float(row[8] or 0),
        "touched_ts": float(row[9] or 0),
        "exp_ts": float(row[10] or 0),
    }


def delete_session(scope: str, token: str) -> None:
    init_db()

    def _w(c):
        c.execute("DELETE FROM tg_session WHERE scope=? AND token=?", (str(scope), str(token)))

    _db._with_retry(_w, retries=2)


def cleanup_expired(limit: int = 2000) -> int:
    init_db()
    now = time.time()

    def _w(c):
        cur = c.execute(
            "DELETE FROM tg_session WHERE exp_ts <= ? LIMIT ?",
            (float(now), int(limit)),
        )
        return int(cur.rowcount or 0)

    try:
        return int(_db._with_retry(_w, retries=2) or 0)
    except Exception:
        # SQLite older versions may not support DELETE...LIMIT; fallback
        def _w2(c):
            cur = c.execute(
                "SELECT scope, token FROM tg_session WHERE exp_ts <= ? LIMIT ?",
                (float(now), int(limit)),
            )
            rows = cur.fetchall() or []
            for scope, token in rows:
                c.execute("DELETE FROM tg_session WHERE scope=? AND token=?", (scope, token))
            return len(rows)

        try:
            return int(_db._with_retry(_w2, retries=2) or 0)
        except Exception:
            biz.detail(
                "ℹ️ [Telegram存储]会话清理失败：无法清理过期的会话记录。"
                "可能原因：数据库连接失败、权限不足、数据库锁定、或 SQLite 版本不支持 DELETE...LIMIT。"
                "影响：过期会话将保留在数据库中,占用存储空间",
                exc_info=True,
            )
            return 0


def find_latest_session(scope: str, chat_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """Find the latest non-expired session for (scope, chat_id, user_id).

    This enables resuming/merging inline-keyboard flows when sessions are stored
    in SQLite (TG_SESSION_STORE=sqlite).
    """
    init_db()
    now = time.time()

    def _r(c):
        return c.execute(
            """
            SELECT scope, token, chat_id, user_id, message_id, data_json, ttl_sec, sliding, created_ts, touched_ts, exp_ts
            FROM tg_session
            WHERE scope=? AND chat_id=? AND user_id=? AND exp_ts > ?
            ORDER BY touched_ts DESC, created_ts DESC
            LIMIT 1
            """,
            (str(scope), int(chat_id), int(user_id), float(now)),
        ).fetchone()

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None

    try:
        data = json.loads(row[5] or "{}")
        if not isinstance(data, dict):
            data = {}
    except (json.JSONDecodeError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]会话数据解析失败：无法解析会话的 JSON 数据。"
            "可能原因：JSON 格式错误、数据损坏、或数据类型不匹配。"
            "影响：将使用空字典作为会话数据,会话状态将丢失",
            scope=scope,
            chat_id=int(chat_id),
            user_id=int(user_id),
            error=str(e),
            exc_info=True,
        )
        data = {}

    return {
        "scope": row[0],
        "token": row[1],
        "chat_id": int(row[2] or 0),
        "user_id": int(row[3] or 0),
        "message_id": int(row[4] or 0),
        "data": data,
        "ttl_sec": int(row[6] or 0),
        "sliding": bool(int(row[7] or 0)),
        "created_ts": float(row[8] or 0),
        "touched_ts": float(row[9] or 0),
        "exp_ts": float(row[10] or 0),
    }
