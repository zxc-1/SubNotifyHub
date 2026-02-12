from __future__ import annotations

"""Failed Telegram update dead-letter persistence."""
import json
import re
import sqlite3
import threading
import time

from core.logging import get_biz_logger

from ..db import _with_retry
from ..schema import init_db

biz = get_biz_logger(__name__)


_FAILED_UPDATE_LAST_PURGE_MONO = 0.0
_FAILED_UPDATE_PURGE_LOCK = threading.Lock()


def record_failed_update(update_id: int, chat_id: int | None, *, error: str, payload: dict, trace: str | None = None) -> None:
    """Persist a failed Telegram update into a small dead-letter table (best-effort)."""
    try:
        init_db()
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 初始化数据库失败：无法连接到 SQLite 数据库，失败更新将无法持久化。"
            "可能原因：磁盘空间不足、文件权限问题或数据库文件损坏。"
            "建议：检查数据目录权限和磁盘空间",
            更新ID=update_id,
            错误=str(e),
        )

    def _sanitize(obj, depth: int = 0):
        """Redact sensitive fields from a Telegram update payload before persisting."""
        if depth > 6:
            return "<...>"
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                kk = str(k or "").lower()
                if any(x in kk for x in ("token", "authorization", "cookie", "secret", "password", "api_key", "apikey")):
                    out[k] = "<redacted>"
                    continue
                # Message text may contain private info; keep short preview only.
                if kk in {"text", "caption"} and isinstance(v, str):
                    out[k] = (v[:120] + "…") if len(v) > 120 else v
                    continue
                out[k] = _sanitize(v, depth + 1)
            return out
        if isinstance(obj, list):
            return [_sanitize(x, depth + 1) for x in obj[:50]]
        if isinstance(obj, str):
            # Bearer <token> or long secrets in strings
            s = obj
            s = re.sub(r"(?i)bearer\s+[A-Za-z0-9\-_.=:+/]{10,}", "Bearer <redacted>", s)
            if len(s) > 800:
                s = s[:800] + "…"
            return s
        return obj

    def _work(c):
        safe_payload = _sanitize(payload or {})
        c.execute(
            "INSERT OR REPLACE INTO failed_update(update_id, chat_id, ts, error, trace, payload) VALUES(?,?,?,?,?,?)",
            (
                int(update_id),
                int(chat_id) if chat_id is not None else None,
                int(time.time()),
                str(error or "")[:500],
                str(trace or "")[:4000],
                json.dumps(safe_payload, ensure_ascii=False)[:8000],
            ),
        )
        return True

    try:
        _with_retry(_work, retries=2)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 记录失败更新失败：无法将失败的 Telegram 更新写入死信表，该记录将丢失。"
            "可能原因：数据库锁定、磁盘空间不足或表结构损坏。"
            "影响：无法通过管理界面查看此失败记录，但不影响正常消息处理",
            更新ID=update_id,
            错误=str(e),
        )


def list_failed_updates(limit: int = 20) -> list[dict]:
    """List recent failed updates (best-effort)."""
    lim = max(1, min(200, int(limit or 20)))

    def _work(c):
        cur = c.execute(
            "SELECT update_id, chat_id, ts, error FROM failed_update ORDER BY ts DESC LIMIT ?",
            (lim,),
        )
        rows = cur.fetchall() if cur is not None else []
        out = []
        for r in rows or []:
            try:
                out.append(
                    {
                        "update_id": int(r[0]),
                        "chat_id": int(r[1]) if r[1] is not None else None,
                        "ts": int(r[2]),
                        "error": str(r[3] or ""),
                    }
                )
            except (ValueError, TypeError, IndexError) as e:
                biz.detail(
                    "ℹ️ 解析失败更新行失败：无法从数据库行中提取更新信息。"
                    "可能原因：数据格式不符合预期或数据损坏。"
                    "影响：该行将被跳过，不影响其他记录的读取",
                    错误=str(e),
                )
                continue
        return out

    try:
        init_db()
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 初始化数据库失败：无法连接到 SQLite 数据库。"
            "可能原因：磁盘空间不足、文件权限问题或数据库文件损坏。"
            "影响：将返回空列表",
            错误=str(e),
        )
    try:
        return _with_retry(_work, retries=1) or []
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 查询失败更新列表失败：无法从数据库读取失败更新记录。"
            "可能原因：数据库文件损坏或查询语句错误。"
            "影响：将返回空列表，管理界面可能显示为空",
            错误=str(e),
        )
        return []



def get_failed_update_detail(update_id: int) -> dict | None:
    """Fetch a single failed update row (including payload + trace) for troubleshooting."""
    try:
        init_db()
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 初始化数据库失败：无法连接到 SQLite 数据库。"
            "可能原因：磁盘空间不足、文件权限问题或数据库文件损坏。"
            "影响：将返回 None，无法查看该更新详情",
            更新ID=update_id,
            错误=str(e),
        )

    uid = int(update_id or 0)
    if uid <= 0:
        return None

    def _work(c):
        # Older DBs may miss `trace` column; attempt a tolerant query first.
        try:
            row = c.execute(
                "SELECT update_id, chat_id, ts, error, trace, payload FROM failed_update WHERE update_id=? LIMIT 1",
                (uid,),
            ).fetchone()
            if not row:
                return None
            return {
                "update_id": int(row[0]),
                "chat_id": int(row[1]) if row[1] is not None else None,
                "ts": int(row[2] or 0),
                "error": str(row[3] or ""),
                "trace": str(row[4] or ""),
                "payload": str(row[5] or ""),
            }
        except sqlite3.OperationalError:
            # Fallback for older schema without trace column
            row = c.execute(
                "SELECT update_id, chat_id, ts, error, payload FROM failed_update WHERE update_id=? LIMIT 1",
                (uid,),
            ).fetchone()
            if not row:
                return None
            return {
                "update_id": int(row[0]),
                "chat_id": int(row[1]) if row[1] is not None else None,
                "ts": int(row[2] or 0),
                "error": str(row[3] or ""),
                "trace": "",
                "payload": str(row[4] or ""),
            }

    try:
        return _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 获取失败更新详情失败：无法从数据库读取指定更新的详细信息。"
            "可能原因：数据库文件损坏或记录不存在。"
            "影响：将返回 None，无法查看该更新的 payload 和 trace",
            更新ID=uid,
            错误=str(e),
        )
        return None
def purge_failed_updates_throttled(
    *, max_age_days: int = 30, max_rows: int = 5000, interval_sec: int = 3600
) -> None:
    """Periodically purge failed_update dead-letter table (best-effort)."""
    global _FAILED_UPDATE_LAST_PURGE_MONO
    try:
        mono = time.monotonic()
    except (OSError, ValueError):
        mono = 0.0
    if (mono - _FAILED_UPDATE_LAST_PURGE_MONO) < float(interval_sec or 0):
        return
    with _FAILED_UPDATE_PURGE_LOCK:
        try:
            mono2 = time.monotonic()
        except (OSError, ValueError):
            mono2 = mono
        if (mono2 - _FAILED_UPDATE_LAST_PURGE_MONO) < float(interval_sec or 0):
            return
        _FAILED_UPDATE_LAST_PURGE_MONO = mono2

    max_age_days = max(1, int(max_age_days or 30))
    max_rows = max(100, int(max_rows or 5000))
    cutoff = int(time.time()) - (max_age_days * 86400)

    def _work(c):
        try:
            c.execute("DELETE FROM failed_update WHERE ts < ?", (int(cutoff),))
        except sqlite3.OperationalError as e:
            biz.detail(
                "ℹ️ 按时间清理失败更新失败：无法删除过期的失败更新记录。"
                "可能原因：数据库锁定或磁盘 I/O 错误。"
                "影响：过期记录将保留，下次清理时重试",
                截止时间=cutoff,
                错误=str(e),
            )
        try:
            row = c.execute("SELECT COUNT(*) FROM failed_update").fetchone()
            cnt = int(row[0] or 0) if row else 0
            if cnt > max_rows:
                extra = cnt - max_rows
                c.execute(
                    "DELETE FROM failed_update WHERE update_id IN (SELECT update_id FROM failed_update ORDER BY ts ASC LIMIT ?)",
                    (int(extra),),
                )
        except sqlite3.OperationalError as e:
            biz.detail(
                "ℹ️ 按数量清理失败更新失败：无法删除超出限制的失败更新记录。"
                "可能原因：数据库锁定或磁盘 I/O 错误。"
                "影响：记录数可能超出限制，下次清理时重试",
                最大行数=max_rows,
                错误=str(e),
            )
        return True

    try:
        init_db()
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 初始化数据库失败：无法连接到 SQLite 数据库进行清理。"
            "可能原因：磁盘空间不足、文件权限问题或数据库文件损坏。"
            "影响：清理操作将跳过，下次调用时重试",
            错误=str(e),
        )
    try:
        _with_retry(_work, retries=1)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 清理失败更新失败：无法执行清理操作。"
            "可能原因：数据库锁定或磁盘 I/O 错误。"
            "影响：失败更新表可能逐渐增大，下次调用时重试",
            错误=str(e),
        )
