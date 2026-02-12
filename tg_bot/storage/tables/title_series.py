from __future__ import annotations

"""Learned TMDB mappings (title fingerprint & global series key)."""
import sqlite3
import time
from typing import Any, Dict, Optional

from core.logging import get_biz_logger

from ..db import _conn, _with_retry, _release_conn

biz = get_biz_logger(__name__)


def get_title_mapping(fp: str) -> Optional[Dict[str, Any]]:
    """Lookup learned mapping by title fingerprint."""
    k = str(fp or '').strip()
    if not k:
        return None
    c = _conn()
    try:
        row = c.execute(
            "SELECT fp, tmdb_id, media_type, title, year, season, confidence, source, updated_at FROM title_tmdb_map WHERE fp=?",
            (k,),
        ).fetchone()
        if not row:
            return None
        return {
            "fp": row[0],
            "tmdb_id": int(row[1]),
            "media_type": row[2],
            "title": row[3] or "",
            "year": row[4],
            "season": row[5],
            "confidence": float(row[6]) if row[6] is not None else None,
            "source": row[7] or "",
            "updated_at": int(row[8]),
        }
    except sqlite3.OperationalError:
        return None
    finally:
        _release_conn(c)


def upsert_title_mapping(
    *,
    fp: str,
    tmdb_id: int,
    media_type: str,
    title: str | None = None,
    year: int | None = None,
    season: int | None = None,
    confidence: float | None = None,
    source: str | None = None,
) -> None:
    """Upsert learned title fingerprint -> TMDB mapping."""
    k = str(fp or '').strip()
    if not k:
        return
    now = int(time.time())
    conf = None
    try:
        if confidence is not None:
            conf = float(confidence)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 标题映射置信度解析失败：无法将置信度值转换为浮点数。"
            "可能原因：输入值格式不正确或类型不匹配。"
            "影响：将使用 None 作为置信度值",
            指纹=fp,
            错误=str(e),
        )
        conf = None
    src = (source or '').strip()[:24]

    def _work(c):
        try:
            c.execute(
                """
                INSERT INTO title_tmdb_map (fp, tmdb_id, media_type, title, year, season, confidence, source, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(fp) DO UPDATE SET
                    tmdb_id=excluded.tmdb_id,
                    media_type=excluded.media_type,
                    title=excluded.title,
                    year=excluded.year,
                    season=excluded.season,
                    confidence=excluded.confidence,
                    source=excluded.source,
                    updated_at=excluded.updated_at
                """,
                (
                    k,
                    int(tmdb_id),
                    str(media_type or 'movie'),
                    str(title or ''),
                    year,
                    season,
                    conf,
                    src,
                    now,
                ),
            )
        except sqlite3.OperationalError:
            return False
        return True

    try:
        _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 标题映射更新失败：无法将标题指纹映射写入数据库。"
            "可能原因：数据库锁定、磁盘空间不足或表结构损坏。"
            "影响：该映射将不会被保存，下次可能需要重新识别",
            指纹=fp,
            错误=str(e),
        )
        return


def get_series_mapping(sk: str) -> Optional[Dict[str, Any]]:
    """Lookup global series-level mapping by series key."""
    k = str(sk or '').strip()
    if not k:
        return None
    c = _conn()
    try:
        row = c.execute(
            "SELECT sk, tmdb_id, media_type, title, year, confidence, source, hit_count, updated_at FROM series_tmdb_map WHERE sk=?",
            (k,),
        ).fetchone()
        if not row:
            return None
        return {
            "sk": row[0],
            "tmdb_id": int(row[1]),
            "media_type": row[2],
            "title": row[3] or "",
            "year": row[4],
            "confidence": float(row[5]) if row[5] is not None else None,
            "source": row[6] or "",
            "hit_count": int(row[7] or 0),
            "updated_at": int(row[8]),
        }
    except sqlite3.OperationalError:
        return None
    finally:
        _release_conn(c)


def upsert_series_mapping(
    *,
    sk: str,
    tmdb_id: int,
    media_type: str,
    title: str | None = None,
    year: int | None = None,
    confidence: float | None = None,
    source: str | None = None,
    hit_inc: int = 0,
) -> None:
    """Upsert global series key -> TMDB mapping."""
    k = str(sk or '').strip()
    if not k:
        return
    now = int(time.time())
    conf = None
    try:
        if confidence is not None:
            conf = float(confidence)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 剧集映射置信度解析失败：无法将置信度值转换为浮点数。"
            "可能原因：输入值格式不正确或类型不匹配。"
            "影响：将使用 None 作为置信度值",
            剧集键=sk,
            错误=str(e),
        )
        conf = None
    src = (source or '').strip()[:24]
    mt = (media_type or '').strip().lower() or 'tv'

    def _work(c):
        try:
            c.execute(
                """
                INSERT INTO series_tmdb_map (sk, tmdb_id, media_type, title, year, confidence, source, hit_count, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(sk) DO UPDATE SET
                    tmdb_id=excluded.tmdb_id,
                    media_type=excluded.media_type,
                    title=excluded.title,
                    year=excluded.year,
                    confidence=excluded.confidence,
                    source=excluded.source,
                    hit_count=series_tmdb_map.hit_count + ?,
                    updated_at=excluded.updated_at
                """,
                (
                    k,
                    int(tmdb_id),
                    mt,
                    str(title or ''),
                    year,
                    conf,
                    src,
                    int(hit_inc),
                    now,
                    int(hit_inc),
                ),
            )
        except sqlite3.OperationalError:
            return False
        return True

    try:
        _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 剧集映射更新失败：无法将剧集键映射写入数据库。"
            "可能原因：数据库锁定、磁盘空间不足或表结构损坏。"
            "影响：该映射将不会被保存，下次可能需要重新识别",
            剧集键=sk,
            错误=str(e),
        )
        return


def delete_title_mappings_by_tmdb_id(tmdb_id: int) -> int:
    """Delete learned title fingerprints that point to a given TMDB id.

    This is used by /unbind to fully remove polluted learned caches that can
    force mis-recognition even after share_code mapping is removed.
    Returns number of rows deleted (best-effort).
    """
    try:
        tid = int(tmdb_id)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 删除标题映射时 TMDB ID 解析失败：无法将 TMDB ID 转换为整数。"
            "可能原因：输入值格式不正确或类型不匹配。"
            "影响：将返回 0，不执行删除操作",
            tmdb_id=tmdb_id,
            错误=str(e),
        )
        return 0

    def _work(c):
        try:
            cur = c.execute("DELETE FROM title_tmdb_map WHERE tmdb_id=?", (tid,))
            return int(getattr(cur, "rowcount", 0) or 0)
        except sqlite3.OperationalError:
            return 0

    try:
        return int(_with_retry(_work) or 0)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 删除标题映射失败：无法从数据库中删除指定 TMDB ID 的标题映射。"
            "可能原因：数据库锁定或磁盘 I/O 错误。"
            "影响：旧的映射将保留，可能导致识别结果不准确",
            tmdb_id=tid,
            错误=str(e),
        )
        return 0


def delete_series_mappings_by_tmdb_id(tmdb_id: int) -> int:
    """Delete learned global series keys that point to a given TMDB id.

    Returns number of rows deleted (best-effort).
    """
    try:
        tid = int(tmdb_id)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 删除剧集映射时 TMDB ID 解析失败：无法将 TMDB ID 转换为整数。"
            "可能原因：输入值格式不正确或类型不匹配。"
            "影响：将返回 0，不执行删除操作",
            tmdb_id=tmdb_id,
            错误=str(e),
        )
        return 0

    def _work(c):
        try:
            cur = c.execute("DELETE FROM series_tmdb_map WHERE tmdb_id=?", (tid,))
            return int(getattr(cur, "rowcount", 0) or 0)
        except sqlite3.OperationalError:
            return 0

    try:
        return int(_with_retry(_work) or 0)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 删除剧集映射失败：无法从数据库中删除指定 TMDB ID 的剧集映射。"
            "可能原因：数据库锁定或磁盘 I/O 错误。"
            "影响：旧的映射将保留，可能导致识别结果不准确",
            tmdb_id=tid,
            错误=str(e),
        )
        return 0
