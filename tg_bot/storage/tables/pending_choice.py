"""Pending candidate-choice persistence.

Used by share flow when multiple TMDB candidates are shown and user must pick.
P1-4 refactor: extracted from tg_bot/storage.py.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from settings.urls import get_115_share_url

from ..db import _conn, _is_locked_error, _release_conn, _with_retry

biz = get_biz_logger(__name__)

PENDING_CHOICE_INSERTS = (
    (
        """
        INSERT OR REPLACE INTO pending_choice (
            token, chat_id, user_id, share_url, share_host, share_code, receive_code,
            season, evidence_title, evidence_year, evidence_media_type, file_sig,
            candidates_json, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        "ehf",
    ),
    (
        """
        INSERT OR REPLACE INTO pending_choice (
            token, chat_id, user_id, share_url, share_code, receive_code, season,
            evidence_title, evidence_year, evidence_media_type, file_sig,
            candidates_json, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        "ef",
    ),
    (
        """
        INSERT OR REPLACE INTO pending_choice (
            token, chat_id, user_id, share_url, share_code, receive_code, season,
            evidence_title, evidence_year, evidence_media_type, candidates_json, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        "e",
    ),
    (
        """
        INSERT OR REPLACE INTO pending_choice (
            token, chat_id, user_id, share_url, share_host, share_code, receive_code,
            season, candidates_json, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        "h",
    ),
    (
        """
        INSERT OR REPLACE INTO pending_choice (
            token, chat_id, user_id, share_url, share_code, receive_code, season,
            candidates_json, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?)
        """,
        "",
    ),
)

PENDING_CHOICE_SELECTS = (
    (
        """
        SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season,
               evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "ehf",
    ),
    (
        """
        SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season,
               evidence_title, evidence_year, evidence_media_type, candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "eh",
    ),
    (
        """
        SELECT token, chat_id, user_id, share_url, share_code, receive_code, season,
               evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "ef",
    ),
    (
        """
        SELECT token, chat_id, user_id, share_url, share_code, receive_code, season,
               evidence_title, evidence_year, evidence_media_type, candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "e",
    ),
    (
        """
        SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season,
               candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "h",
    ),
    (
        """
        SELECT token, chat_id, user_id, share_url, share_code, receive_code, season, candidates_json, created_at
        FROM pending_choice WHERE token=?
        """,
        "",
    ),
)


def _build_full_share_url(share_code: str, receive_code: str | None, share_host: str | None = None) -> str:
    """Build a full share URL, preserving user's preferred host when possible."""
    sc = str(share_code or "").strip()
    if not sc:
        return ""
    rc = str(receive_code or "").strip() or None
    try:
        from integrations.share115 import build_share_url

        return build_share_url(sc, rc, share_host)
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享链接构建模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用默认的 115 分享链接格式",
            错误=str(e),
        )
        return get_115_share_url(sc, rc)


def _redact_pending_share_url(share_url: str, share_code: str | None, receive_code: str | None) -> str:
    """Redact sensitive fields in share_url before persisting.

    Prefer storing a safe canonical URL (host + /s/<code>) when possible.
    """
    u = str(share_url or "").strip()
    if not u:
        return ""
    if u.startswith("quick_sub:") or u.startswith("mh:"):
        return u

    sc = str(share_code or "").strip()
    try:
        from integrations.share115 import build_share_url, pick_share_host_from_url

        host = pick_share_host_from_url(u)
        if sc:
            return build_share_url(sc, None, host)
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享链接脱敏模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用简化的链接格式或正则脱敏",
            错误=str(e),
        )
        if sc:
            return get_115_share_url(sc)

    # Fallback: redact password-like params in the original URL.
    return re.sub(r"(?i)(password|receive_code|pwd|code)=([^&#\s]+)", r"\1=***", u)


def _normalize_pending_share_host(share_host: str | None, share_url: str) -> str:
    host = str(share_host or "").strip()
    try:
        from integrations.share115 import normalize_share_host as _nsh
        from integrations.share115 import pick_share_host_from_url as _phu

        if not host:
            host = _phu(str(share_url or ""))
        return _nsh(host)
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享主机规范化模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用原始主机名，可能不符合规范格式",
            错误=str(e),
        )
        return (host or "").strip().lower()


def _pending_choice_insert_params(
    mode: str,
    *,
    token: str,
    chat_id: int,
    user_id: int,
    stored_url: str,
    host: str,
    share_code: str | None,
    receive_code: str | None,
    season: int | None,
    evidence_title: str | None,
    evidence_year: int | None,
    evidence_media_type: str | None,
    file_sig: str | None,
    candidates_json: str,
    created_at: int,
) -> tuple[Any, ...]:
    common = (
        token,
        int(chat_id),
        int(user_id),
        str(stored_url or ""),
        str(share_code or ""),
        str(receive_code or ""),
        int(season) if season is not None else None,
    )
    evidence = (
        str(evidence_title or ""),
        int(evidence_year) if evidence_year is not None else None,
        str(evidence_media_type or ""),
    )
    if mode == "ehf":
        return (
            token,
            int(chat_id),
            int(user_id),
            str(stored_url or ""),
            str(host or ""),
            str(share_code or ""),
            str(receive_code or ""),
            int(season) if season is not None else None,
            *evidence,
            str(file_sig or ""),
            candidates_json,
            created_at,
        )
    if mode == "ef":
        return (*common, *evidence, str(file_sig or ""), candidates_json, created_at)
    if mode == "e":
        return (*common, *evidence, candidates_json, created_at)
    if mode == "h":
        return (
            token,
            int(chat_id),
            int(user_id),
            str(stored_url or ""),
            str(host or ""),
            str(share_code or ""),
            str(receive_code or ""),
            int(season) if season is not None else None,
            candidates_json,
            created_at,
        )
    return (*common, candidates_json, created_at)


def _execute_pending_choice_insert(
    c: sqlite3.Connection,
    *,
    token: str,
    chat_id: int,
    user_id: int,
    stored_url: str,
    host: str,
    share_code: str | None,
    receive_code: str | None,
    season: int | None,
    evidence_title: str | None,
    evidence_year: int | None,
    evidence_media_type: str | None,
    file_sig: str | None,
    candidates_json: str,
    created_at: int,
) -> None:
    last_error: sqlite3.OperationalError | None = None
    for statement, mode in PENDING_CHOICE_INSERTS:
        try:
            c.execute(
                statement,
                _pending_choice_insert_params(
                    mode,
                    token=token,
                    chat_id=chat_id,
                    user_id=user_id,
                    stored_url=stored_url,
                    host=host,
                    share_code=share_code,
                    receive_code=receive_code,
                    season=season,
                    evidence_title=evidence_title,
                    evidence_year=evidence_year,
                    evidence_media_type=evidence_media_type,
                    file_sig=file_sig,
                    candidates_json=candidates_json,
                    created_at=created_at,
                ),
            )
            return
        except sqlite3.OperationalError as exc:
            if _is_locked_error(exc):
                raise
            last_error = exc
    if last_error is not None:
        raise last_error


def _fetch_pending_choice_row(c: sqlite3.Connection, token: str) -> tuple[str, Any] | None:
    for statement, mode in PENDING_CHOICE_SELECTS:
        try:
            row = c.execute(statement, (token,)).fetchone()
            if row:
                return mode, row
        except sqlite3.OperationalError:
            continue
    return None


def _pending_choice_candidates_index(mode: str) -> int:
    return {"ehf": 12, "eh": 11, "ef": 11, "e": 10, "h": 8}.get(mode, 7)


def _parse_pending_choice_candidates(token: str, row: Any, mode: str) -> list[dict[str, Any]]:
    try:
        candidates = json.loads(row[_pending_choice_candidates_index(mode)] or "[]")
        return candidates if isinstance(candidates, list) else []
    except (json.JSONDecodeError, TypeError, IndexError) as e:
        biz.detail(
            "ℹ️ 解析待选候选项失败：无法解析数据库中存储的候选项 JSON 数据。"
            "可能原因：JSON 格式损坏或数据类型不匹配。"
            "影响：将返回空候选列表，用户可能需要重新发起选择",
            令牌=token,
            错误=str(e),
        )
        return []


def _unpack_pending_choice_row(mode: str, row: Any) -> dict[str, Any]:
    if mode == "ehf":
        return {
            "share_host": str(row[4] or "").strip(),
            "share_code": str(row[5] or "").strip(),
            "receive_code": str(row[6] or "").strip(),
            "season": row[7],
            "evidence_title": row[8] or "",
            "evidence_year": row[9],
            "evidence_media_type": row[10] or "",
            "file_sig": str(row[11] or "").strip(),
            "created_at": int(row[13]),
        }
    if mode == "eh":
        return {
            "share_host": str(row[4] or "").strip(),
            "share_code": str(row[5] or "").strip(),
            "receive_code": str(row[6] or "").strip(),
            "season": row[7],
            "evidence_title": row[8] or "",
            "evidence_year": row[9],
            "evidence_media_type": row[10] or "",
            "file_sig": "",
            "created_at": int(row[12]),
        }
    if mode == "ef":
        return {
            "share_host": "",
            "share_code": str(row[4] or "").strip(),
            "receive_code": str(row[5] or "").strip(),
            "season": row[6],
            "evidence_title": row[7] or "",
            "evidence_year": row[8],
            "evidence_media_type": row[9] or "",
            "file_sig": str(row[10] or "").strip(),
            "created_at": int(row[12]),
        }
    if mode == "e":
        return {
            "share_host": "",
            "share_code": str(row[4] or "").strip(),
            "receive_code": str(row[5] or "").strip(),
            "season": row[6],
            "evidence_title": row[7] or "",
            "evidence_year": row[8],
            "evidence_media_type": row[9] or "",
            "file_sig": "",
            "created_at": int(row[11]),
        }
    if mode == "h":
        return {
            "share_host": str(row[4] or "").strip(),
            "share_code": str(row[5] or "").strip(),
            "receive_code": str(row[6] or "").strip(),
            "season": row[7],
            "evidence_title": "",
            "evidence_year": None,
            "evidence_media_type": "",
            "file_sig": "",
            "created_at": int(row[9]),
        }
    return {
        "share_host": "",
        "share_code": str(row[4] or "").strip(),
        "receive_code": str(row[5] or "").strip(),
        "season": row[6],
        "evidence_title": "",
        "evidence_year": None,
        "evidence_media_type": "",
        "file_sig": "",
        "created_at": int(row[8]),
    }


def _derive_pending_choice_share_host(token: str, stored_url: str, share_host: str) -> str:
    if share_host:
        return share_host
    try:
        from integrations.share115 import normalize_share_host as _nsh
        from integrations.share115 import pick_share_host_from_url as _phu

        return _nsh(_phu(stored_url))
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享主机提取模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用空主机名，链接可能使用默认格式",
            令牌=token,
            错误=str(e),
        )
        return ""


def create_pending_choice(
    *,
    chat_id: int,
    user_id: int,
    share_url: str,
    share_host: str | None = None,
    share_code: str | None,
    receive_code: str | None,
    season: int | None,
    evidence_title: str | None,
    evidence_year: int | None,
    evidence_media_type: str | None,
    file_sig: str | None = None,
    candidates: List[Dict[str, Any]],
) -> str:
    token = uuid.uuid4().hex[:12]
    now = int(time.time())
    stored_url = _redact_pending_share_url(str(share_url or ""), share_code, receive_code)
    host = _normalize_pending_share_host(share_host, share_url)
    candidates_json = json.dumps(candidates or [], ensure_ascii=False)

    def _work(c: sqlite3.Connection) -> None:
        _execute_pending_choice_insert(
            c,
            token=token,
            chat_id=chat_id,
            user_id=user_id,
            stored_url=stored_url,
            host=host,
            share_code=share_code,
            receive_code=receive_code,
            season=season,
            evidence_title=evidence_title,
            evidence_year=evidence_year,
            evidence_media_type=evidence_media_type,
            file_sig=file_sig,
            candidates_json=candidates_json,
            created_at=now,
        )

    _with_retry(_work)
    return token


def get_pending_choice(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    c = _conn()
    try:
        fetched = _fetch_pending_choice_row(c, token)
        if fetched is None:
            return None
        mode, row = fetched
        cands = _parse_pending_choice_candidates(token, row, mode)
        stored_url = str(row[3] or "")
        unpacked = _unpack_pending_choice_row(mode, row)
        share_host = _derive_pending_choice_share_host(token, stored_url, unpacked["share_host"])

        runtime_url = stored_url
        share_code = unpacked["share_code"]
        receive_code = unpacked["receive_code"]
        if share_code and (not stored_url.startswith("quick_sub:")) and (not stored_url.startswith("mh:")):
            runtime_url = _build_full_share_url(share_code, receive_code, share_host or None)

        return {
            "token": row[0],
            "chat_id": int(row[1]),
            "user_id": int(row[2]),
            "share_url": runtime_url,
            "share_host": share_host,
            "share_code": share_code,
            "receive_code": receive_code,
            "season": unpacked["season"],
            "evidence_title": unpacked["evidence_title"],
            "evidence_year": unpacked["evidence_year"],
            "evidence_media_type": unpacked["evidence_media_type"],
            "file_sig": unpacked["file_sig"],
            "candidates": cands,
            "created_at": unpacked["created_at"],
        }
    finally:
        try:
            _release_conn(c)
        except Exception as e:
            biz.detail(
                "ℹ️ 释放数据库连接失败：无法正常释放 SQLite 连接回池。"
                "可能原因：连接已被其他操作关闭或连接池状态异常。"
                "影响：可能导致连接泄漏，但不影响数据完整性",
                令牌=token,
                错误=str(e),
            )


def delete_pending_choice(token: str) -> None:
    if not token:
        return

    def _work(c):
        c.execute("DELETE FROM pending_choice WHERE token=?", (str(token),))
        return True

    try:
        _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 删除待选项失败：无法从数据库中删除指定的待选记录。可能原因：数据库锁定或记录不存在。影响：该记录将保留，可能导致用户重复看到选择提示",
            令牌=token,
            错误=str(e),
        )
        return


def cleanup_pending(max_age_seconds: int = 1800) -> int:
    """Delete stale pending items. Returns deleted rows."""
    now = int(time.time())
    cutoff = now - int(max_age_seconds)

    def _work(c):
        cur = c.execute("DELETE FROM pending_choice WHERE created_at < ?", (int(cutoff),))
        try:
            return int(cur.rowcount or 0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail(
                "ℹ️ 清理过期待选项时获取行数失败：无法获取删除操作影响的行数。可能原因：数据库驱动返回了非预期的结果。影响：将返回 0，但清理操作可能已成功执行",
                错误=str(e),
            )
            return 0

    try:
        return int(_with_retry(_work) or 0)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 清理过期待选项失败：无法删除过期的待选记录。可能原因：数据库锁定或磁盘 I/O 错误。影响：过期记录将保留，下次清理时重试",
            错误=str(e),
        )
        return 0
