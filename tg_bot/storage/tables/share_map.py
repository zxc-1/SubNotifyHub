"""Share-code -> TMDB mapping persistence.

P1-4 refactor: extracted from tg_bot/storage.py.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from ..db import _conn, _is_locked_error, _release_conn, _with_retry

biz = get_biz_logger(__name__)

CURRENT_SHARE_MAP_UPSERT = """
INSERT INTO share_tmdb_map (
    share_code, content_hash, receive_code, share_host, tmdb_id, media_type,
    title, year, season, strength, confidence, evidence_title,
    evidence_year, file_sig, updated_at
)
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
"""

CURRENT_SHARE_MAP_NO_HOST_UPSERT = """
INSERT INTO share_tmdb_map (
    share_code, content_hash, receive_code, tmdb_id, media_type, title,
    year, season, strength, confidence, evidence_title, evidence_year,
    file_sig, updated_at
)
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
"""

LEGACY_SHARE_MAP_WITH_SEASON_UPSERT = """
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
"""

LEGACY_SHARE_MAP_NO_SEASON_UPSERT = """
INSERT INTO share_tmdb_map (share_code, receive_code, tmdb_id, media_type, title, year, updated_at)
VALUES (?,?,?,?,?,?,?)
ON CONFLICT(share_code) DO UPDATE SET
    receive_code=(CASE WHEN excluded.receive_code<>'' THEN excluded.receive_code ELSE share_tmdb_map.receive_code END),
    tmdb_id=excluded.tmdb_id,
    media_type=excluded.media_type,
    title=excluded.title,
    year=excluded.year,
    updated_at=excluded.updated_at
"""

LEGACY_SHARE_MAP_MINIMAL_UPSERT = """
INSERT OR REPLACE INTO share_tmdb_map (share_code, receive_code, tmdb_id, media_type, updated_at)
VALUES (?,?,?,?,?)
"""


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
            "ℹ️ 分享码规范化失败：无法将分享码转换为小写格式。可能原因：输入值类型不符合预期。影响：将使用原始格式，可能导致大小写不一致的重复记录",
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
                "SELECT share_code, content_hash, receive_code, share_host, tmdb_id, media_type, title, year, season, strength, confidence, "
                "evidence_title, evidence_year, file_sig, updated_at "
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


def _coerce_confidence(share_code: str, confidence: float | None) -> float | None:
    try:
        return float(confidence) if confidence is not None else None
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 映射置信度解析失败：无法将置信度值转换为浮点数。可能原因：输入值格式不正确或类型不匹配。影响：将使用 None 作为置信度值",
            分享码=share_code,
            错误=str(e),
        )
        return None


def _normalize_share_host(share_code: str, share_host: str | None) -> str:
    host_norm = str(share_host or "").strip()
    try:
        from integrations.share115 import normalize_share_host as _nsh

        return _nsh(host_norm) if host_norm else ""
    except ImportError as e:
        biz.detail(
            "ℹ️ 导入分享主机规范化模块失败：无法加载 integrations.share115 模块。"
            "可能原因：模块文件缺失或 Python 路径配置错误。"
            "影响：将使用原始主机名，可能不符合规范格式",
            分享码=share_code,
            错误=str(e),
        )
        return (host_norm or "").strip().lower()


def _share_map_history_limit(share_code: str) -> int:
    try:
        limit = int(getattr(get_settings(), "SHARE_TMDB_MAP_HISTORY", 3) or 3)
    except (AttributeError, TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ 获取历史记录限制失败：无法读取 SHARE_TMDB_MAP_HISTORY 配置。可能原因：配置项未定义或值格式错误。影响：将使用默认值 3",
            分享码=share_code,
            错误=str(e),
        )
        limit = 3
    return max(1, min(10, limit))


def _trim_share_map_history(c: sqlite3.Connection, share_code: str, *, detail_prefix: str = "") -> None:
    limit = _share_map_history_limit(share_code)
    try:
        c.execute(
            "DELETE FROM share_tmdb_map WHERE share_code=? AND rowid NOT IN ("
            "SELECT rowid FROM share_tmdb_map WHERE share_code=? ORDER BY updated_at DESC LIMIT ?)",
            (share_code, share_code, limit),
        )
    except sqlite3.OperationalError as e:
        biz.detail(
            f"ℹ️ 历史记录清理失败{detail_prefix}：无法删除超出限制的历史映射记录。"
            "可能原因：数据库锁定或表结构不兼容。"
            "影响：历史记录可能超出限制，但不影响正常功能",
            分享码=share_code,
            错误=str(e),
        )


def _mapping_payload(
    *,
    share_code: str,
    receive_code: str | None,
    host_norm: str,
    tmdb_id: int,
    media_type: str,
    title: str | None,
    year: int | None,
    season: int | None,
    strength: str,
    confidence: float | None,
    evidence_title: str | None,
    evidence_year: int | None,
    file_sig: str | None,
    now: int,
) -> dict[str, Any]:
    file_sig_norm = str(file_sig or "").strip()
    return {
        "share_code": share_code,
        "content_hash": _extract_content_hash(file_sig_norm),
        "receive_code": receive_code or "",
        "share_host": host_norm or "",
        "tmdb_id": int(tmdb_id),
        "media_type": str(media_type or "movie"),
        "title": title or "",
        "year": year,
        "season": season,
        "strength": strength,
        "confidence": confidence,
        "evidence_title": (evidence_title or "") if evidence_title is not None else "",
        "evidence_year": evidence_year,
        "file_sig": file_sig_norm,
        "updated_at": now,
    }


def _current_schema_params(payload: dict[str, Any]) -> tuple[Any, ...]:
    return (
        payload["share_code"],
        payload["content_hash"],
        payload["receive_code"],
        payload["share_host"],
        payload["tmdb_id"],
        payload["media_type"],
        payload["title"],
        payload["year"],
        payload["season"],
        payload["strength"],
        payload["confidence"],
        payload["evidence_title"],
        payload["evidence_year"],
        payload["file_sig"],
        payload["updated_at"],
    )


def _current_schema_no_host_params(payload: dict[str, Any]) -> tuple[Any, ...]:
    return (
        payload["share_code"],
        payload["content_hash"],
        payload["receive_code"],
        payload["tmdb_id"],
        payload["media_type"],
        payload["title"],
        payload["year"],
        payload["season"],
        payload["strength"],
        payload["confidence"],
        payload["evidence_title"],
        payload["evidence_year"],
        payload["file_sig"],
        payload["updated_at"],
    )


def _legacy_share_map_params(payload: dict[str, Any], *, include_season: bool) -> tuple[Any, ...]:
    base = (
        payload["share_code"],
        payload["receive_code"],
        payload["tmdb_id"],
        payload["media_type"],
        payload["title"],
        payload["year"],
    )
    if include_season:
        return (*base, payload["season"], payload["updated_at"])
    return (*base, payload["updated_at"])


def _minimal_share_map_params(payload: dict[str, Any]) -> tuple[Any, ...]:
    return (
        payload["share_code"],
        payload["receive_code"],
        payload["tmdb_id"],
        payload["media_type"],
        payload["updated_at"],
    )


def _record_share_map_fallback(payload: dict[str, Any], *, fallback_mode: str) -> None:
    biz.detail(
        "ℹ️ share_tmdb_map 兼容 fallback 命中：当前写入已降级到兼容路径。",
        事件="share_tmdb_map_fallback_used",
        fallback_mode=fallback_mode,
        share_code=payload["share_code"],
        tmdb_id=payload["tmdb_id"],
        content_hash=payload["content_hash"],
        season=payload["season"],
    )


def _try_upsert_current_schema(c: sqlite3.Connection, payload: dict[str, Any]) -> None:
    c.execute(CURRENT_SHARE_MAP_UPSERT, _current_schema_params(payload))
    _trim_share_map_history(c, payload["share_code"])


def _try_upsert_current_schema_without_host(c: sqlite3.Connection, payload: dict[str, Any]) -> bool:
    try:
        c.execute(CURRENT_SHARE_MAP_NO_HOST_UPSERT, _current_schema_no_host_params(payload))
        _trim_share_map_history(c, payload["share_code"], detail_prefix="（回退模式）")
        _record_share_map_fallback(payload, fallback_mode="current_schema_without_host")
        return True
    except sqlite3.OperationalError:
        return False


def _ensure_legacy_share_tmdb_map(c: sqlite3.Connection, share_code: str) -> None:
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
            "ℹ️ 创建旧版映射表失败：无法创建 share_tmdb_map 表。可能原因：数据库文件损坏或权限不足。影响：映射功能可能无法正常工作",
            分享码=share_code,
            错误=str(e),
        )


def _fallback_upsert_legacy_schema(c: sqlite3.Connection, payload: dict[str, Any], error: sqlite3.OperationalError) -> None:
    msg = str(error).lower()
    if "share_host" in msg and _try_upsert_current_schema_without_host(c, payload):
        return
    if "no such table" in msg:
        _ensure_legacy_share_tmdb_map(c, payload["share_code"])

    try:
        c.execute(
            LEGACY_SHARE_MAP_WITH_SEASON_UPSERT,
            _legacy_share_map_params(payload, include_season=True),
        )
        _record_share_map_fallback(payload, fallback_mode="legacy_with_season")
        return
    except sqlite3.OperationalError:
        pass

    try:
        c.execute(
            LEGACY_SHARE_MAP_NO_SEASON_UPSERT,
            _legacy_share_map_params(payload, include_season=False),
        )
        _record_share_map_fallback(payload, fallback_mode="legacy_no_season")
        return
    except sqlite3.OperationalError:
        c.execute(LEGACY_SHARE_MAP_MINIMAL_UPSERT, _minimal_share_map_params(payload))
        _record_share_map_fallback(payload, fallback_mode="legacy_minimal")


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
    payload = _mapping_payload(
        share_code=share_code,
        receive_code=receive_code,
        host_norm=_normalize_share_host(share_code, share_host),
        tmdb_id=tmdb_id,
        media_type=media_type,
        title=title,
        year=year,
        season=season,
        strength=st,
        confidence=_coerce_confidence(share_code, confidence),
        evidence_title=evidence_title,
        evidence_year=evidence_year,
        file_sig=file_sig,
        now=now,
    )

    def _work(c: sqlite3.Connection) -> None:
        try:
            _try_upsert_current_schema(c, payload)
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise
            _fallback_upsert_legacy_schema(c, payload, e)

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
