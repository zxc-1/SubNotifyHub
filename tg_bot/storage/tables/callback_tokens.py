from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from core.suppress import safe_hash8

from .. import db as _db
from ..schema import init_db

biz = get_biz_logger(__name__)


def put_payload(payload: Dict[str, Any], *, ttl_sec: int = 3600) -> str:
    """Store callback payload and return short token."""
    init_db()
    tok = uuid.uuid4().hex[:10]
    now = time.time()
    exp = now + max(60, int(ttl_sec or 3600))
    payload_s = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"))

    def _w(c):
        c.execute(
            "INSERT OR REPLACE INTO tg_callback_token(token, payload_json, created_ts, exp_ts) VALUES(?,?,?,?)",
            (tok, payload_s, float(now), float(exp)),
        )

    _db._with_retry(_w, retries=2)
    return tok


def get_payload(token: str) -> Optional[Dict[str, Any]]:
    init_db()
    now = time.time()

    def _r(c):
        row = c.execute(
            "SELECT payload_json, exp_ts FROM tg_callback_token WHERE token=? LIMIT 1",
            (str(token),),
        ).fetchone()
        return row

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None
    try:
        exp = float(row[1] or 0)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]回调令牌过期时间解析失败：无法将过期时间转换为浮点数。"
            "可能原因：数据库中的过期时间格式异常、数据类型错误、或字段为空。"
            "影响：将假设令牌已过期,该令牌将无法使用",
            token_hash=safe_hash8(token),
            error=str(e),
            exc_info=True,
        )
        exp = 0.0
    if exp and exp <= now:
        try:
            delete_token(token)
        except Exception as e:
            biz.detail(
                "ℹ️ [Telegram存储]删除过期回调令牌失败：无法从数据库中删除过期的回调令牌。"
                "可能原因：数据库连接失败、权限不足、或数据库锁定。"
                "影响：过期令牌将保留在数据库中,占用存储空间",
                token_hash=safe_hash8(token),
                error=str(e),
                exc_info=True,
            )
        return None
    try:
        d = json.loads(row[0] or "{}")
        if isinstance(d, dict):
            return d
    except (json.JSONDecodeError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]回调令牌 payload 解析失败：无法解析回调令牌的 JSON 数据。"
            "可能原因：JSON 格式错误、数据损坏、或数据类型不匹配。"
            "影响：该回调令牌将无法使用,用户操作可能失败",
            token_hash=safe_hash8(token),
            error=str(e),
            exc_info=True,
        )
    return None


def delete_token(token: str) -> None:
    init_db()

    def _w(c):
        c.execute("DELETE FROM tg_callback_token WHERE token=?", (str(token),))

    _db._with_retry(_w, retries=2)


def cleanup_expired(limit: int = 2000) -> int:
    init_db()
    now = time.time()
    try:
        delete_limit = max(0, int(limit))
    except (TypeError, ValueError):
        delete_limit = 2000

    def _w(c):
        cur = c.execute(
            "DELETE FROM tg_callback_token WHERE exp_ts <= ? LIMIT ?",
            (float(now), delete_limit),
        )
        return int(cur.rowcount or 0)

    try:
        return int(_db._with_retry(_w, retries=2) or 0)
    except Exception:

        def _w2(c):
            cur = c.execute(
                "SELECT token FROM tg_callback_token WHERE exp_ts <= ? LIMIT ?",
                (float(now), delete_limit),
            )
            rows = cur.fetchall() or []
            for (token,) in rows:
                c.execute("DELETE FROM tg_callback_token WHERE token=?", (str(token),))
            return len(rows)

        try:
            return int(_db._with_retry(_w2, retries=2) or 0)
        except Exception as e:
            biz.detail(
                "ℹ️ [Telegram存储]回调令牌清理失败：无法清理过期的回调令牌。"
                "可能原因：数据库连接失败、权限不足、数据库锁定、或 SQLite 版本不支持 DELETE...LIMIT。"
                "影响：过期令牌将保留在数据库中,占用存储空间",
                error=str(e),
                exc_info=True,
            )
            return 0
