from __future__ import annotations

"""Share-code -> TMDB mapping persistence.

P1-4 refactor: extracted from tg_bot/storage.py.
"""
import sqlite3
import time
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from ..db import _conn, _with_retry, _is_locked_error, _release_conn

biz = get_biz_logger(__name__)


def _extract_content_hash(file_sig: str | None) -> str:
    """Extract stable content hash from a file signature.

    `file_sig` may contain a structured signature like:
      v2:<content_sha1>:<hint_sha1>

    For persistence and de-dup we only want the stable *content* part.
    For legacy rows, file_sig may be a plain sha1 and is already stable.
    """
    s = str(file_sig or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith("v2:") or low.startswith("v3:"):
        parts = s.split(":", 2)
        if len(parts) >= 2 and str(parts[1]).strip():
            return str(parts[1]).strip()
        return ""
    # Legacy: plain sha1 (or similar) - keep as-is.
    return s


def _norm_share_code(sc: str) -> str:
    """Normalize share_code for stable storage/lookup.

    Users may paste mixed-case share codes from wrappers/shorteners.
    Treat share_code as case-insensitive to avoid DB duplicates and cache misses.
    """
    try:
        return str(sc or "").strip().lower()
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 分享码规范化失败：无法将分享码转换为小写格式。"
            "可能原因：输入值类型不符合预期。"
            "影响：将使用原始格式，可能导致大小写不一致的重复记录",
            分享码=sc,
            错误=str(e),
        )
        return str(sc or "").strip()


def get_mapping(share_code: str) -> Optional[Dict[str, Any]]:
    if not share_code:
        return None
    sc = _norm_share_code(share_code)
    if not sc:
        return None
    c = _conn()
    try:
        try:
            row = c.execute(
                "SELECT share_code, content_hash, receive_code, share_host, tmdb_id, media_type, title, year, season, strength, confidence, evidence_title, evidence_year, file_sig, updated_at "
                "FROM share_tmdb_map WHERE lower(share_code)=? "
                "ORDER BY (CASE WHEN COALESCE(strength,'strong')='strong' THEN 1 ELSE 0 END) DESC, updated_at DESC "
                "LIMIT 1",
                (sc.lower(),),
            ).fetchone()
            if not row:
                return None
            return {
                "share_code": row[0],
                "content_hash": row[1] or "",
                "receive_code": row[2] or "",
                "share_host": row[3] or "",
                "tmdb_id": int(row[4]),
                "media_type": row[5] or "movie",
                "title": row[6] or "",
                "year": row[7],
                "season": row[8],
                "strength": (row[9] or "strong"),
                "confidence": float(row[10]) if row[10] is not None else None,
                "evidence_title": row[11] or "",
                "evidence_year": row[12],
                "file_sig": row[13] or "",
                "updated_at": int(row[14] or 0),
            }
        except sqlite3.OperationalError:
            # Backward-compat: older schema doesn't have the extra columns.
            row = c.execute(
                "SELECT share_code, receive_code, tmdb_id, media_type, title, year, season, updated_at "
                "FROM share_tmdb_map WHERE lower(share_code)=? ORDER BY updated_at DESC LIMIT 1",
                (sc.lower(),),
            ).fetchone()
            if not row:
                return None
            return {
                "share_code": row[0],
                "receive_code": row[1] or "",
                "share_host": "",
                "tmdb_id": int(row[2]),
                "media_type": row[3] or "movie",
                "title": row[4] or "",
                "year": row[5],
                "season": row[6],
                "strength": "strong",
                "confidence": None,
                "evidence_title": "",
                "evidence_year": None,
                "file_sig": "",
                "updated_at": int(row[7] or 0),
            }
    finally:
        try:
            _release_conn(c)
        except Exception as e:
            biz.detail(
                "ℹ️ 释放数据库连接失败：无法正常释放 SQLite 连接回池。"
                "可能原因：连接已被其他操作关闭或连接池状态异常。"
                "影响：可能导致连接泄漏，但不影响数据完整性",
                分享码=share_code,
                错误=str(e),
            )


def upsert_mapping(
    *,
    share_code: str,
    receive_code: str | None,
    share_host: str | None = None,
    tmdb_id: int,
    media_type: str,
    title: str | None = None,
    year: int | None = None,
    season: int | None = None,
    strength: str | None = None,
    confidence: float | None = None,
    evidence_title: str | None = None,
    evidence_year: int | None = None,
    file_sig: str | None = None,
) -> None:
    """Upsert share_code -> TMDB mapping."""
    if not share_code:
        return
    share_code = _norm_share_code(share_code)
    if not share_code:
        return
    now = int(time.time())

    st = (strength or "strong").strip().lower()
    if st not in {"strong", "weak"}:
        st = "strong"

    conf = None
    try:
        if confidence is not None:
            conf = float(confidence)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 映射置信度解析失败：无法将置信度值转换为浮点数。"
            "可能原因：输入值格式不正确或类型不匹配。"
            "影响：将使用 None 作为置信度值",
            分享码=share_code,
            错误=str(e),
        )
        conf = None

    # Normalize and persist share host (115cdn.com vs 115.com) when available.
    host_norm = str(share_host or "").strip()
    try:
        from integrations.share115 import normalize_share_host as _nsh
        if host_norm:
            host_norm = _nsh(host_norm)
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享主机规范化模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用原始主机名，可能不符合规范格式",
            分享码=share_code,
            错误=str(e),
        )
        host_norm = (host_norm or "").strip().lower()

    def _work(c: sqlite3.Connection) -> None:
        fs = str(file_sig or "").strip()
        ch = _extract_content_hash(fs)
        try:
            c.execute(
                """
                INSERT INTO share_tmdb_map (share_code, content_hash, receive_code, share_host, tmdb_id, media_type, title, year, season, strength, confidence, evidence_title, evidence_year, file_sig, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(share_code, content_hash) DO UPDATE SET
                    receive_code=(CASE WHEN excluded.receive_code<>'' THEN excluded.receive_code ELSE share_tmdb_map.receive_code END),
                    share_host=(CASE
                        WHEN excluded.share_host='' THEN share_tmdb_map.share_host
                        WHEN share_tmdb_map.share_host='' THEN excluded.share_host
                        WHEN lower(excluded.share_host) LIKE '%115cdn.com' AND lower(share_tmdb_map.share_host) NOT LIKE '%115cdn.com' THEN excluded.share_host
                        ELSE share_tmdb_map.share_host
                    END),
                    tmdb_id=excluded.tmdb_id,
                    media_type=excluded.media_type,
                    title=excluded.title,
                    year=excluded.year,
                    season=excluded.season,
                    strength=excluded.strength,
                    confidence=excluded.confidence,
                    evidence_title=excluded.evidence_title,
                    evidence_year=excluded.evidence_year,
                    file_sig=(CASE WHEN excluded.file_sig<>'' THEN excluded.file_sig ELSE share_tmdb_map.file_sig END),
                    updated_at=excluded.updated_at
                """,
                (
                    share_code,
                    ch,
                    receive_code or "",
                    host_norm or "",
                    int(tmdb_id),
                    str(media_type or "movie"),
                    title or "",
                    year,
                    season,
                    st,
                    conf,
                    (evidence_title or "") if evidence_title is not None else "",
                    evidence_year,
                    fs,
                    now,
                ),
            )

            # Keep a small history per share_code to avoid unbounded growth.
            try:
                limit = int(getattr(get_settings(), "SHARE_TMDB_MAP_HISTORY", 3) or 3)
            except (AttributeError, TypeError, ValueError) as e:
                biz.detail(
                    "ℹ️ 获取历史记录限制失败：无法读取 SHARE_TMDB_MAP_HISTORY 配置。"
                    "可能原因：配置项未定义或值格式错误。"
                    "影响：将使用默认值 3",
                    分享码=share_code,
                    错误=str(e),
                )
                limit = 3
            limit = max(1, min(10, limit))
            try:
                c.execute(
                    "DELETE FROM share_tmdb_map WHERE share_code=? AND rowid NOT IN ("
                    "SELECT rowid FROM share_tmdb_map WHERE share_code=? ORDER BY updated_at DESC LIMIT ?)",
                    (share_code, share_code, limit),
                )
            except sqlite3.OperationalError as e:
                biz.detail(
                    "ℹ️ 历史记录清理失败：无法删除超出限制的历史映射记录。"
                    "可能原因：数据库锁定或表结构不兼容。"
                    "影响：历史记录可能超出限制，但不影响正常功能",
                    分享码=share_code,
                    错误=str(e),
                )
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise
            # Backward compatibility for older DB schemas.
            # Some users may have a legacy share_tmdb_map with fewer columns (or share_code-only PK).
            # Try a progressive fallback so the bot never crashes on manual pick.
            msg = str(e).lower()
            # If DB has v2 schema (content_hash PK) but doesn't have share_host yet, retry without share_host.
            if "share_host" in msg:
                try:
                    c.execute(
                        """
                        INSERT INTO share_tmdb_map (share_code, content_hash, receive_code, tmdb_id, media_type, title, year, season, strength, confidence, evidence_title, evidence_year, file_sig, updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(share_code, content_hash) DO UPDATE SET
                            receive_code=(CASE WHEN excluded.receive_code<>'' THEN excluded.receive_code ELSE share_tmdb_map.receive_code END),
                            tmdb_id=excluded.tmdb_id,
                            media_type=excluded.media_type,
                            title=excluded.title,
                            year=excluded.year,
                            season=excluded.season,
                            strength=excluded.strength,
                            confidence=excluded.confidence,
                            evidence_title=excluded.evidence_title,
                            evidence_year=excluded.evidence_year,
                            file_sig=(CASE WHEN excluded.file_sig<>'' THEN excluded.file_sig ELSE share_tmdb_map.file_sig END),
                            updated_at=excluded.updated_at
                        """,
                        (
                            share_code,
                            ch,
                            receive_code or "",
                            int(tmdb_id),
                            str(media_type or "movie"),
                            title or "",
                            year,
                            season,
                            st,
                            conf,
                            (evidence_title or "") if evidence_title is not None else "",
                            evidence_year,
                            fs,
                            now,
                        ),
                    )
                    # history trim (best-effort)
                    try:
                        limit = int(getattr(get_settings(), "SHARE_TMDB_MAP_HISTORY", 3) or 3)
                    except (AttributeError, TypeError, ValueError) as e:
                        biz.detail(
                            "ℹ️ 获取历史记录限制失败（回退模式）：无法读取 SHARE_TMDB_MAP_HISTORY 配置。"
                            "可能原因：配置项未定义或值格式错误。"
                            "影响：将使用默认值 3",
                            分享码=share_code,
                            错误=str(e),
                        )
                        limit = 3
                    limit = max(1, min(10, limit))
                    try:
                        c.execute(
                            "DELETE FROM share_tmdb_map WHERE share_code=? AND rowid NOT IN ("
                            "SELECT rowid FROM share_tmdb_map WHERE share_code=? ORDER BY updated_at DESC LIMIT ?)",
                            (share_code, share_code, limit),
                        )
                    except sqlite3.OperationalError as e:
                        biz.detail(
                            "ℹ️ 历史记录清理失败（回退模式）：无法删除超出限制的历史映射记录。"
                            "可能原因：数据库锁定或表结构不兼容。"
                            "影响：历史记录可能超出限制，但不影响正常功能",
                            分享码=share_code,
                            错误=str(e),
                        )
                    return
                except sqlite3.OperationalError:
                    pass


            # If table is missing entirely, create a minimal legacy table and retry.
            if "no such table" in msg:
                try:
                    c.execute(
                        """
                        CREATE TABLE IF NOT EXISTS share_tmdb_map (
                            share_code TEXT PRIMARY KEY,
                            receive_code TEXT,
                            tmdb_id INTEGER NOT NULL,
                            media_type TEXT NOT NULL,
                            title TEXT,
                            year INTEGER,
                            season INTEGER,
                            updated_at INTEGER NOT NULL
                        )
                        """
                    )
                except sqlite3.Error as e:
                    biz.detail(
                        "ℹ️ 创建旧版映射表失败：无法创建 share_tmdb_map 表。"
                        "可能原因：数据库文件损坏或权限不足。"
                        "影响：映射功能可能无法正常工作",
                        分享码=share_code,
                        错误=str(e),
                    )

            # 1) Try legacy schema with season column
            try:
                c.execute(
                    """
                    INSERT INTO share_tmdb_map (share_code, receive_code, tmdb_id, media_type, title, year, season, updated_at)
                    VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(share_code) DO UPDATE SET
                        receive_code=(CASE WHEN excluded.receive_code<>'' THEN excluded.receive_code ELSE share_tmdb_map.receive_code END),
                        tmdb_id=excluded.tmdb_id,
                        media_type=excluded.media_type,
                        title=excluded.title,
                        year=excluded.year,
                        season=excluded.season,
                        updated_at=excluded.updated_at
                    """,
                    (
                        share_code,
                        receive_code or "",
                        int(tmdb_id),
                        str(media_type or "movie"),
                        title or "",
                        year,
                        season,
                        now,
                    ),
                )
                return
            except sqlite3.OperationalError:
                pass

            # 2) Even older: no season column
            try:
                c.execute(
                    """
                    INSERT INTO share_tmdb_map (share_code, receive_code, tmdb_id, media_type, title, year, updated_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(share_code) DO UPDATE SET
                        receive_code=(CASE WHEN excluded.receive_code<>'' THEN excluded.receive_code ELSE share_tmdb_map.receive_code END),
                        tmdb_id=excluded.tmdb_id,
                        media_type=excluded.media_type,
                        title=excluded.title,
                        year=excluded.year,
                        updated_at=excluded.updated_at
                    """,
                    (
                        share_code,
                        receive_code or "",
                        int(tmdb_id),
                        str(media_type or "movie"),
                        title or "",
                        year,
                        now,
                    ),
                )
                return
            except sqlite3.OperationalError:
                # Last resort: minimal columns
                c.execute(
                    """
                    INSERT OR REPLACE INTO share_tmdb_map (share_code, receive_code, tmdb_id, media_type, updated_at)
                    VALUES (?,?,?,?,?)
                    """,
                    (
                        share_code,
                        receive_code or "",
                        int(tmdb_id),
                        str(media_type or "movie"),
                        now,
                    ),
                )

    _with_retry(_work)


def delete_mapping(share_code: str) -> bool:
    """Delete mapping by share_code. Returns True if deleted."""
    if not share_code:
        return False

    share_code = _norm_share_code(share_code)
    if not share_code:
        return False

    def _work(c: sqlite3.Connection) -> int:
        cur = c.execute("DELETE FROM share_tmdb_map WHERE lower(share_code)=?", (str(share_code).lower(),))
        return int(cur.rowcount or 0)

    rc = _with_retry(_work)
    return bool(rc and rc > 0)
