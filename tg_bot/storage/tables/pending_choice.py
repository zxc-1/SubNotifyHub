from __future__ import annotations

"""Pending candidate-choice persistence.

Used by share flow when multiple TMDB candidates are shown and user must pick.
P1-4 refactor: extracted from tg_bot/storage.py.
"""
import json
import re
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from settings.urls import get_115_share_url

from ..db import _conn, _with_retry, _is_locked_error, _release_conn

biz = get_biz_logger(__name__)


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

    # Preserve preferred host (115cdn.com vs 115.com) for later reconstruction.
    host = str(share_host or "").strip()
    try:
        from integrations.share115 import pick_share_host_from_url as _phu, normalize_share_host as _nsh
        if not host:
            host = _phu(str(share_url or ""))
        host = _nsh(host)
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享主机规范化模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用原始主机名，可能不符合规范格式",
            错误=str(e),
        )
        host = (host or "").strip().lower()

    def _work(c: sqlite3.Connection) -> None:
        try:
            # New schema (with share_host + evidence columns + file_sig)
            c.execute(
                "INSERT OR REPLACE INTO pending_choice (token, chat_id, user_id, share_url, share_host, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    int(chat_id),
                    int(user_id),
                    str(stored_url or ""),
                    str(host or ""),
                    str(share_code or ""),
                    str(receive_code or ""),
                    int(season) if season is not None else None,
                    str(evidence_title or ""),
                    int(evidence_year) if evidence_year is not None else None,
                    str(evidence_media_type or ""),
                    str(file_sig or ""),
                    json.dumps(candidates or [], ensure_ascii=False),
                    now,
                ),
            )
            return
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise

        # Backward compat:
        # 1) DB has evidence columns + file_sig but not share_host
        try:
            c.execute(
                "INSERT OR REPLACE INTO pending_choice (token, chat_id, user_id, share_url, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    int(chat_id),
                    int(user_id),
                    str(stored_url or ""),
                    str(share_code or ""),
                    str(receive_code or ""),
                    int(season) if season is not None else None,
                    str(evidence_title or ""),
                    int(evidence_year) if evidence_year is not None else None,
                    str(evidence_media_type or ""),
                    str(file_sig or ""),
                    json.dumps(candidates or [], ensure_ascii=False),
                    now,
                ),
            )
            return
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise

        # 2) DB has evidence columns but no file_sig/share_host
        try:
            c.execute(
                "INSERT OR REPLACE INTO pending_choice (token, chat_id, user_id, share_url, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, candidates_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    int(chat_id),
                    int(user_id),
                    str(stored_url or ""),
                    str(share_code or ""),
                    str(receive_code or ""),
                    int(season) if season is not None else None,
                    str(evidence_title or ""),
                    int(evidence_year) if evidence_year is not None else None,
                    str(evidence_media_type or ""),
                    json.dumps(candidates or [], ensure_ascii=False),
                    now,
                ),
            )
            return
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise

        # 3) DB has share_host but no evidence columns
        try:
            c.execute(
                "INSERT OR REPLACE INTO pending_choice (token, chat_id, user_id, share_url, share_host, share_code, receive_code, season, candidates_json, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    int(chat_id),
                    int(user_id),
                    str(stored_url or ""),
                    str(host or ""),
                    str(share_code or ""),
                    str(receive_code or ""),
                    int(season) if season is not None else None,
                    json.dumps(candidates or [], ensure_ascii=False),
                    now,
                ),
            )
            return
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise

        # 4) Legacy schema
        c.execute(
            "INSERT OR REPLACE INTO pending_choice (token, chat_id, user_id, share_url, share_code, receive_code, season, candidates_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                token,
                int(chat_id),
                int(user_id),
                str(stored_url or ""),
                str(share_code or ""),
                str(receive_code or ""),
                int(season) if season is not None else None,
                json.dumps(candidates or [], ensure_ascii=False),
                now,
            ),
        )

    _with_retry(_work)
    return token


def get_pending_choice(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    c = _conn()
    try:
        row = None
        mode = ""  # "ehf" evidence+host+file_sig, "eh" evidence+host, "ef" evidence+file_sig, "e" evidence, "h" host, "" legacy
        try:
            row = c.execute(
                "SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at FROM pending_choice WHERE token=?",
                (token,),
            ).fetchone()
            mode = "ehf"
        except sqlite3.OperationalError:
            try:
                row = c.execute(
                    "SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, candidates_json, created_at FROM pending_choice WHERE token=?",
                    (token,),
                ).fetchone()
                mode = "eh"
            except sqlite3.OperationalError:
                try:
                    row = c.execute(
                        "SELECT token, chat_id, user_id, share_url, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, file_sig, candidates_json, created_at FROM pending_choice WHERE token=?",
                        (token,),
                    ).fetchone()
                    mode = "ef"
                except sqlite3.OperationalError:
                    try:
                        row = c.execute(
                            "SELECT token, chat_id, user_id, share_url, share_code, receive_code, season, evidence_title, evidence_year, evidence_media_type, candidates_json, created_at FROM pending_choice WHERE token=?",
                            (token,),
                        ).fetchone()
                        mode = "e"
                    except sqlite3.OperationalError:
                        try:
                            row = c.execute(
                                "SELECT token, chat_id, user_id, share_url, share_host, share_code, receive_code, season, candidates_json, created_at FROM pending_choice WHERE token=?",
                                (token,),
                            ).fetchone()
                            mode = "h"
                        except sqlite3.OperationalError:
                            row = c.execute(
                                "SELECT token, chat_id, user_id, share_url, share_code, receive_code, season, candidates_json, created_at FROM pending_choice WHERE token=?",
                                (token,),
                            ).fetchone()
                            mode = ""

        if not row:
            return None

        try:
            if mode == "ehf":
                cands_raw = row[12]
            elif mode == "eh":
                cands_raw = row[11]
            elif mode == "ef":
                cands_raw = row[11]
            elif mode == "e":
                cands_raw = row[10]
            else:
                cands_raw = row[8] if mode == "h" else row[7]
            cands = json.loads(cands_raw or "[]")
            if not isinstance(cands, list):
                cands = []
        except (json.JSONDecodeError, TypeError, IndexError) as e:
            biz.detail(
                "ℹ️ 解析待选候选项失败：无法解析数据库中存储的候选项 JSON 数据。"
                "可能原因：JSON 格式损坏或数据类型不匹配。"
                "影响：将返回空候选列表，用户可能需要重新发起选择",
                令牌=token,
                错误=str(e),
            )
            cands = []

        stored_url = str(row[3] or "")
        file_sig = ""
        if mode == "ehf":
            share_host = str(row[4] or "").strip()
            sc = str(row[5] or "").strip()
            rc = str(row[6] or "").strip()
            season = row[7]
            evidence_title = row[8] or ""
            evidence_year = row[9]
            evidence_media_type = row[10] or ""
            file_sig = str(row[11] or "").strip()
            created_at = int(row[13])
        elif mode == "eh":
            share_host = str(row[4] or "").strip()
            sc = str(row[5] or "").strip()
            rc = str(row[6] or "").strip()
            season = row[7]
            evidence_title = row[8] or ""
            evidence_year = row[9]
            evidence_media_type = row[10] or ""
            created_at = int(row[12])
        elif mode == "ef":
            share_host = ""
            sc = str(row[4] or "").strip()
            rc = str(row[5] or "").strip()
            season = row[6]
            evidence_title = row[7] or ""
            evidence_year = row[8]
            evidence_media_type = row[9] or ""
            file_sig = str(row[10] or "").strip()
            created_at = int(row[12])
        elif mode == "e":
            share_host = ""
            sc = str(row[4] or "").strip()
            rc = str(row[5] or "").strip()
            season = row[6]
            evidence_title = row[7] or ""
            evidence_year = row[8]
            evidence_media_type = row[9] or ""
            created_at = int(row[11])
        elif mode == "h":
            share_host = str(row[4] or "").strip()
            sc = str(row[5] or "").strip()
            rc = str(row[6] or "").strip()
            season = row[7]
            evidence_title = ""
            evidence_year = None
            evidence_media_type = ""
            created_at = int(row[9])
        else:
            share_host = ""
            sc = str(row[4] or "").strip()
            rc = str(row[5] or "").strip()
            season = row[6]
            evidence_title = ""
            evidence_year = None
            evidence_media_type = ""
            created_at = int(row[8])

        # Derive host from stored_url when DB doesn't have it (best-effort).
        if not share_host:
            try:
                from integrations.share115 import pick_share_host_from_url as _phu, normalize_share_host as _nsh
                share_host = _nsh(_phu(stored_url))
            except ImportError as e:
                biz.detail(
                    "ℹ️ 导入分享主机提取模块失败：无法加载 integrations.share115 模块。"
                    "可能原因：模块文件缺失或 Python 路径配置错误。"
                    "影响：将使用空主机名，链接可能使用默认格式",
                    令牌=token,
                    错误=str(e),
                )
                share_host = ""

        runtime_url = stored_url
        if sc and (not stored_url.startswith("quick_sub:")) and (not stored_url.startswith("mh:")):
            runtime_url = _build_full_share_url(sc, rc, share_host or None)

        return {
            "token": row[0],
            "chat_id": int(row[1]),
            "user_id": int(row[2]),
            "share_url": runtime_url,
            "share_host": share_host,
            "share_code": sc,
            "receive_code": rc,
            "season": season,
            "evidence_title": evidence_title,
            "evidence_year": evidence_year,
            "evidence_media_type": evidence_media_type,
            "file_sig": file_sig,
            "candidates": cands,
            "created_at": created_at,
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
            "ℹ️ 删除待选项失败：无法从数据库中删除指定的待选记录。"
            "可能原因：数据库锁定或记录不存在。"
            "影响：该记录将保留，可能导致用户重复看到选择提示",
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
                "ℹ️ 清理过期待选项时获取行数失败：无法获取删除操作影响的行数。"
                "可能原因：数据库驱动返回了非预期的结果。"
                "影响：将返回 0，但清理操作可能已成功执行",
                错误=str(e),
            )
            return 0

    try:
        return int(_with_retry(_work) or 0)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 清理过期待选项失败：无法删除过期的待选记录。"
            "可能原因：数据库锁定或磁盘 I/O 错误。"
            "影响：过期记录将保留，下次清理时重试",
            错误=str(e),
        )
        return 0
