from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, Optional

from core.logging import get_biz_logger

from .. import db as _db
from ..schema import init_db

biz = get_biz_logger(__name__)


def new_job_id() -> str:
    return uuid.uuid4().hex[:12]


def create_job(*, chat_id: int, user_id: int, job_type: str, payload: Dict[str, Any]) -> str:
    init_db()
    jid = new_job_id()
    now = time.time()
    p = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"))

    def _w(c):
        c.execute(
            """
            INSERT INTO tg_job(
                job_id, chat_id, user_id, job_type, status, payload_json,
                progress, message, result_json, cancel_requested,
                created_ts, updated_ts
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (jid, int(chat_id), int(user_id), str(job_type), "queued", p, 0.0, "", None, 0, float(now), float(now)),
        )

    _db._with_retry(_w, retries=2)
    return jid


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    init_db()

    def _r(c):
        return c.execute(
            """
            SELECT job_id, chat_id, user_id, job_type, status, payload_json, progress, message, result_json, cancel_requested, created_ts, updated_ts
            FROM tg_job WHERE job_id=? LIMIT 1
            """,
            (str(job_id),),
        ).fetchone()

    row = _db._with_retry(_r, retries=2)
    if not row:
        return None
    try:
        payload = json.loads(row[5] or "{}")
        if not isinstance(payload, dict):
            payload = {}
    except (json.JSONDecodeError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]任务 payload 解析失败：无法解析任务的 JSON 数据。"
            "可能原因：JSON 格式错误、数据损坏、或数据类型不匹配。"
            "影响：将使用空字典作为 payload,任务可能无法正常执行",
            job_id=job_id,
            error=str(e),
            exc_info=True,
        )
        payload = {}
    try:
        result = json.loads(row[8]) if row[8] else None
    except (json.JSONDecodeError, TypeError) as e:
        biz.detail(
            "ℹ️ [Telegram存储]任务 result 解析失败：无法解析任务结果的 JSON 数据。"
            "可能原因：JSON 格式错误、数据损坏、或数据类型不匹配。"
            "影响：将使用原始字符串作为结果,可能影响结果的使用",
            job_id=job_id,
            error=str(e),
            exc_info=True,
        )
        result = row[8]
    return {
        "job_id": row[0],
        "chat_id": int(row[1] or 0),
        "user_id": int(row[2] or 0),
        "job_type": row[3],
        "status": row[4],
        "payload": payload,
        "progress": float(row[6] or 0.0),
        "message": row[7] or "",
        "result": result,
        "cancel_requested": bool(int(row[9] or 0)),
        "created_ts": float(row[10] or 0.0),
        "updated_ts": float(row[11] or 0.0),
    }


# 允许更新的列名白名单（防止 SQL 注入）
_ALLOWED_UPDATE_COLUMNS = frozenset({"status", "progress", "message", "result_json", "updated_ts"})


def update_job(
    job_id: str,
    *,
    status: Optional[str] = None,
    progress: Optional[float] = None,
    message: Optional[str] = None,
    result: Any = None,
) -> None:
    init_db()
    now = time.time()
    cols = []
    vals = []
    if status is not None:
        cols.append("status=?")
        vals.append(str(status))
    if progress is not None:
        cols.append("progress=?")
        vals.append(float(progress))
    if message is not None:
        cols.append("message=?")
        vals.append(str(message))
    if result is not None:
        try:
            rj = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram存储]任务 result 序列化失败：无法将任务结果序列化为 JSON。"
                "可能原因：结果对象包含不可序列化的数据类型、循环引用、或数据结构过于复杂。"
                "影响：将使用字符串形式保存结果,可能影响结果的使用",
                job_id=job_id,
                error=str(e),
                exc_info=True,
            )
            rj = json.dumps({"result": str(result)}, ensure_ascii=False, separators=(",", ":"))
        cols.append("result_json=?")
        vals.append(rj)

    cols.append("updated_ts=?")
    vals.append(float(now))
    vals.append(str(job_id))

    # 安全检查：验证所有列名都在白名单中（防止 SQL 注入）
    for col_expr in cols:
        col_name = col_expr.split("=")[0].strip()
        if col_name not in _ALLOWED_UPDATE_COLUMNS:
            biz.fail(
                "⚠️ [安全]检测到非法列名：尝试更新不在白名单中的数据库列。可能原因：代码逻辑错误或潜在的安全攻击。影响：操作已被阻止，任务状态未更新。"
                "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                job_id=job_id,
                invalid_column=col_name,
                allowed_columns=list(_ALLOWED_UPDATE_COLUMNS),
            )
            raise ValueError(f"Invalid column name: {col_name}")

    def _w(c):
        c.execute(f"UPDATE tg_job SET {', '.join(cols)} WHERE job_id=?", tuple(vals))

    _db._with_retry(_w, retries=2)


def request_cancel(job_id: str) -> None:
    init_db()
    now = time.time()

    def _w(c):
        c.execute(
            "UPDATE tg_job SET cancel_requested=1, updated_ts=? WHERE job_id=?",
            (float(now), str(job_id)),
        )

    _db._with_retry(_w, retries=2)


def cleanup_finished(older_than_sec: int = 7 * 24 * 3600) -> int:
    init_db()
    now = time.time()
    cutoff = now - max(3600, int(older_than_sec or 0))

    def _w(c):
        cur = c.execute(
            "DELETE FROM tg_job WHERE updated_ts < ? AND status IN ('done','failed','cancelled')",
            (float(cutoff),),
        )
        return int(cur.rowcount or 0)

    try:
        return int(_db._with_retry(_w, retries=2) or 0)
    except Exception as e:
        biz.detail(
            "ℹ️ [Telegram存储]任务清理失败：无法清理已完成的任务记录。"
            "可能原因：数据库连接失败、权限不足、或数据库锁定。"
            "影响：已完成的任务将保留在数据库中,占用存储空间",
            error=str(e),
            exc_info=True,
        )
        return 0
