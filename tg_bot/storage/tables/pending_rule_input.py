"""Pending text input for hotlist rule editor.

We store a single pending input per (chat_id, user_id). This keeps the UX simple:
the next text message from the user in the same chat will be treated as the answer.

This table is intentionally tiny and does not attempt to be a general workflow engine.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from core.logging import get_biz_logger

from ..db import _with_retry
from ..schema import init_db

biz = get_biz_logger(__name__)


def upsert_pending_rule_input(
    *,
    chat_id: int,
    user_id: int,
    owner_chat_id: int,
    list_key: str,
    list_url: str,
    chat_type: str,
    message_id: int,
    panel_token: str,
    field: str,
    extra: str = "",
) -> None:
    """Insert/replace the pending input for (chat_id, user_id)."""
    init_db()

    ts = int(time.time())

    def _work(c) -> None:
        c.execute(
            """
            INSERT OR REPLACE INTO pending_rule_input
            (chat_id, user_id, owner_chat_id, list_key, list_url, chat_type, message_id, panel_token, field, extra, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(chat_id),
                int(user_id),
                int(owner_chat_id),
                str(list_key or ""),
                str(list_url or ""),
                str(chat_type or ""),
                int(message_id),
                str(panel_token or ""),
                str(field or ""),
                str(extra or ""),
                int(ts),
            ),
        )

    _with_retry(_work)


def get_pending_rule_input(*, chat_id: int, user_id: int, max_age_seconds: int = 30 * 60) -> Optional[Dict[str, Any]]:
    """Get the pending input record for (chat_id, user_id).

    Read-time TTL (H4): 过期回收不能只依赖外部 cleanup 任务。若记录早于
    max_age_seconds，则视为不存在并顺手删除，避免陈旧的 pending 状态吞掉用户后续消息。
    """
    init_db()
    ttl = int(max_age_seconds or 0)
    cutoff = int(time.time()) - ttl if ttl > 0 else None

    def _work(c) -> Optional[Dict[str, Any]]:
        cur = c.execute(
            """
            SELECT chat_id, user_id, owner_chat_id, list_key, list_url, chat_type, message_id, panel_token, field, extra, created_at
            FROM pending_rule_input
            WHERE chat_id=? AND user_id=?
            """,
            (int(chat_id), int(user_id)),
        )
        row = cur.fetchone()
        if not row:
            return None
        if cutoff is not None and int(row[10] or 0) < cutoff:
            # Expired: proactively delete so it cannot linger and consume a later message.
            c.execute(
                "DELETE FROM pending_rule_input WHERE chat_id=? AND user_id=?",
                (int(chat_id), int(user_id)),
            )
            return None
        # sqlite3 default row is tuple; map by index
        return {
            "chat_id": int(row[0]),
            "user_id": int(row[1]),
            "owner_chat_id": int(row[2]),
            "list_key": str(row[3] or ""),
            "list_url": str(row[4] or ""),
            "chat_type": str(row[5] or ""),
            "message_id": int(row[6]),
            "panel_token": str(row[7] or ""),
            "field": str(row[8] or ""),
            "extra": str(row[9] or ""),
            "created_at": int(row[10] or 0),
        }

    return _with_retry(_work)


def delete_pending_rule_input(*, chat_id: int, user_id: int) -> int:
    """Delete pending input record. Returns deleted rows."""
    init_db()

    def _work(c) -> int:
        cur = c.execute(
            "DELETE FROM pending_rule_input WHERE chat_id=? AND user_id=?",
            (int(chat_id), int(user_id)),
        )
        try:
            return int(cur.rowcount or 0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail(
                "ℹ️ 删除待处理规则输入时获取行数失败：无法获取删除操作影响的行数。"
                "可能原因：数据库驱动返回了非预期的结果。"
                "影响：将返回 0，但删除操作可能已成功执行",
                聊天ID=chat_id,
                用户ID=user_id,
                错误=str(e),
            )
            return 0

    return int(_with_retry(_work) or 0)


def cleanup_pending_rule_input(max_age_seconds: int = 30 * 60) -> int:
    """Delete stale pending inputs. Returns deleted rows."""
    init_db()
    cutoff = int(time.time()) - int(max_age_seconds or 1800)

    def _work(c) -> int:
        cur = c.execute("DELETE FROM pending_rule_input WHERE created_at < ?", (int(cutoff),))
        try:
            return int(cur.rowcount or 0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail(
                "ℹ️ 清理过期规则输入时获取行数失败：无法获取删除操作影响的行数。"
                "可能原因：数据库驱动返回了非预期的结果。"
                "影响：将返回 0，但清理操作可能已成功执行",
                错误=str(e),
            )
            return 0

    return int(_with_retry(_work) or 0)
