"""Persistent offline dedup and pending-dup decisions."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger

from ..db import _conn, _is_locked_error, _release_conn, _with_retry
from ..schema import init_db as init_db

biz = get_biz_logger(__name__)


_OFFLINE_DEDUP_PURGE_LOCK = threading.Lock()
_OFFLINE_DEDUP_LAST_PURGE_MONO = 0.0
_OFFLINE_DEDUP_MIN_PURGE_INTERVAL = 300.0  # seconds
_OFFLINE_BATCH_CHUNK = 500
_OFFLINE_MAX_KEY_LENGTH = 512


def offline_dedup_purge(*, now: float, ttl_seconds: float) -> None:
    """Purge expired offline dedup entries (best-effort, throttled)."""
    ttl = float(ttl_seconds or 0)
    if ttl <= 0:
        return

    interval = min(_OFFLINE_DEDUP_MIN_PURGE_INTERVAL, max(1.0, ttl))
    mono = time.monotonic()
    global _OFFLINE_DEDUP_LAST_PURGE_MONO
    if (mono - _OFFLINE_DEDUP_LAST_PURGE_MONO) < interval:
        return

    with _OFFLINE_DEDUP_PURGE_LOCK:
        mono = time.monotonic()
        if (mono - _OFFLINE_DEDUP_LAST_PURGE_MONO) < interval:
            return

        cutoff = float(now) - ttl

        def _work(c: sqlite3.Connection) -> None:
            c.execute("DELETE FROM offline_dedup WHERE ts < ?", (cutoff,))

        try:
            _with_retry(_work)
        except Exception:
            biz.detail(
                "ℹ️ 离线去重清理失败：无法删除过期的离线任务去重记录。可能原因：数据库锁定或磁盘 I/O 错误。影响：去重表可能逐渐增大，但不影响正常功能",
                exc_info=True,
            )
        _OFFLINE_DEDUP_LAST_PURGE_MONO = mono


def offline_dedup_mark_if_new(key: str, *, now: float, ttl_seconds: float) -> bool:
    """Return True if key is NEW within ttl_seconds, False if DUP."""
    if not key:
        return True

    ttl = float(ttl_seconds or 0)

    def _work(c: sqlite3.Connection) -> bool:
        row = c.execute("SELECT ts FROM offline_dedup WHERE k = ?", (key,)).fetchone()
        if row and ttl > 0:
            try:
                last_ts = float(row[0] or 0)
                if (float(now) - last_ts) < ttl:
                    return False
            except Exception:
                biz.detail(
                    "ℹ️ 离线去重时间戳解析失败：无法解析数据库中的时间戳值。可能原因：数据格式不符合预期或数据损坏。影响：将视为新记录继续处理",
                    exc_info=True,
                )

        c.execute(
            "INSERT INTO offline_dedup(k, ts) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET ts=excluded.ts",
            (key, float(now)),
        )
        return True

    try:
        return bool(_with_retry(_work))
    except Exception:
        biz.detail(
            "ℹ️ 离线去重标记失败：无法在数据库中标记去重记录。可能原因：数据库锁定或磁盘空间不足。影响：将视为新记录继续处理，可能导致重复任务",
            exc_info=True,
        )
        return True


def _normalize_unique_keys(keys: List[str]) -> list[str]:
    return [k for k in dict.fromkeys([str(x) for x in keys]) if k]


def _validate_offline_key_batch(part: list[str], *, label: str) -> None:
    for key in part:
        if not isinstance(key, str):
            biz.warn(
                f"⚠️ [安全]检测到非字符串类型的键：{label}键必须是字符串类型。"
                "可能原因：数据类型错误或代码逻辑问题。"
                "影响：该键将被跳过。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                键类型=type(key).__name__,
            )
            continue
        if len(key) > _OFFLINE_MAX_KEY_LENGTH:
            biz.warn(
                f"⚠️ [安全]检测到超长键：{label}键长度超过限制。"
                "可能原因：数据异常或潜在的 DoS 攻击。"
                f"影响：该键将被截断到 {_OFFLINE_MAX_KEY_LENGTH} 字符。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                键长度=len(key),
                最大长度=_OFFLINE_MAX_KEY_LENGTH,
            )


def _load_recent_dedup_entries(c: sqlite3.Connection, uniq: list[str], *, cutoff: float) -> dict[str, float]:
    existing: Dict[str, float] = {}
    for index in range(0, len(uniq), _OFFLINE_BATCH_CHUNK):
        part = uniq[index : index + _OFFLINE_BATCH_CHUNK]
        if not part:
            continue
        _validate_offline_key_batch(part, label="离线去重")
        placeholders = ",".join(["?"] * len(part))
        rows = c.execute(
            f"SELECT k, ts FROM offline_dedup WHERE k IN ({placeholders}) AND ts >= ?",
            (*part, cutoff),
        ).fetchall()
        for key, ts in rows or []:
            try:
                existing[str(key)] = float(ts or 0)
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ 离线去重时间戳解析失败：无法解析数据库中的时间戳值。可能原因：数据格式不符合预期或数据损坏。影响：该记录将使用默认时间戳 0",
                    键=key,
                    错误=str(e),
                )
                existing[str(key)] = 0.0
    return existing


def _build_dedup_mask(keys: List[str], existing: dict[str, float], *, now: float, ttl: float) -> tuple[list[bool], dict[str, float]]:
    mask: List[bool] = []
    to_upsert: Dict[str, float] = {}
    for key in keys:
        normalized = str(key or "").strip()
        if not normalized:
            mask.append(True)
            continue
        last_ts = existing.get(normalized)
        if last_ts is not None and (float(now) - float(last_ts or 0.0)) < ttl:
            mask.append(False)
            continue
        mask.append(True)
        existing[normalized] = float(now)
        to_upsert[normalized] = float(now)
    return mask, to_upsert


def _upsert_dedup_entries(c: sqlite3.Connection, to_upsert: dict[str, float]) -> None:
    if not to_upsert:
        return
    rows = [(key, ts) for key, ts in to_upsert.items()]
    c.executemany(
        "INSERT INTO offline_dedup(k, ts) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET ts=excluded.ts",
        rows,
    )


def _load_seen_counts(c: sqlite3.Connection, uniq: list[str]) -> Dict[str, int]:
    existing: Dict[str, int] = {}
    for index in range(0, len(uniq), _OFFLINE_BATCH_CHUNK):
        part = uniq[index : index + _OFFLINE_BATCH_CHUNK]
        if not part:
            continue
        _validate_offline_key_batch(part, label="离线计数")
        placeholders = ",".join(["?"] * len(part))
        rows = c.execute(f"SELECT k, cnt FROM offline_seen WHERE k IN ({placeholders})", part).fetchall()
        for key, cnt in rows or []:
            try:
                existing[str(key)] = int(cnt or 0)
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ 离线计数解析失败：无法解析数据库中的计数值。可能原因：数据格式不符合预期或数据损坏。影响：该记录将使用默认计数 0",
                    键=key,
                    错误=str(e),
                )
                existing[str(key)] = 0
    return existing


def _build_seen_write_plan(keys: List[str], existing: Dict[str, int], *, now: float) -> tuple[List[int], list[tuple], list[tuple]]:
    counts: List[int] = []
    to_insert: List[tuple] = []
    to_update: List[tuple] = []
    for key in keys:
        normalized = str(key or "").strip()
        if not normalized:
            counts.append(1)
            continue
        old = existing.get(normalized)
        if old is None or old <= 0:
            counts.append(1)
            to_insert.append((normalized, 1, float(now), float(now)))
            existing[normalized] = 1
            continue
        new = int(old) + 1
        counts.append(new)
        to_update.append((new, float(now), normalized))
        existing[normalized] = new
    return counts, to_insert, to_update


def _write_seen_inserts(c: sqlite3.Connection, rows: list[tuple]) -> None:
    if not rows:
        return
    try:
        c.executemany(
            "INSERT OR IGNORE INTO offline_seen(k, cnt, first_ts, last_ts) VALUES(?, ?, ?, ?)",
            rows,
        )
    except sqlite3.OperationalError as e:
        if _is_locked_error(e):
            raise
        c.executemany(
            "INSERT OR IGNORE INTO offline_seen(k, cnt, ts) VALUES(?, ?, ?)",
            [(key, cnt, ts) for (key, cnt, ts, _ts2) in rows],
        )


def _write_seen_updates(c: sqlite3.Connection, rows: list[tuple]) -> None:
    if not rows:
        return
    try:
        c.executemany("UPDATE offline_seen SET cnt=?, last_ts=? WHERE k=?", rows)
    except sqlite3.OperationalError as e:
        if _is_locked_error(e):
            raise
        c.executemany("UPDATE offline_seen SET cnt=?, ts=? WHERE k=?", rows)


def offline_dedup_filter_new(keys: List[str], *, now: float, ttl_seconds: float) -> List[bool]:
    """Batch dedup check + mark."""
    if not keys:
        return []

    ttl = float(ttl_seconds or 0)
    if ttl <= 0:
        return [True] * len(keys)

    cutoff = float(now) - ttl

    # Opportunistic purge (throttled)
    offline_dedup_purge(now=float(now), ttl_seconds=ttl)

    def _work(c: sqlite3.Connection) -> List[bool]:
        existing = _load_recent_dedup_entries(c, _normalize_unique_keys(keys), cutoff=cutoff)
        mask, to_upsert = _build_dedup_mask(keys, existing, now=float(now), ttl=ttl)
        _upsert_dedup_entries(c, to_upsert)
        return mask

    try:
        return list(_with_retry(_work))
    except Exception:
        biz.detail(
            "ℹ️ 离线去重过滤失败：无法执行批量去重检查。可能原因：数据库锁定或查询超时。影响：将所有记录视为新记录，可能导致重复任务",
            exc_info=True,
        )
        return [True] * len(keys)


def offline_seen_bump(keys: List[str], *, now: float) -> List[int]:
    """Increment persistent seen counter for each key and return the new counts."""
    if not keys:
        return []

    uniq = _normalize_unique_keys(keys)

    def _work(c: sqlite3.Connection) -> List[int]:
        existing = _load_seen_counts(c, uniq)
        counts, to_insert, to_update = _build_seen_write_plan(keys, existing, now=float(now))
        _write_seen_inserts(c, to_insert)
        _write_seen_updates(c, to_update)
        return counts

    try:
        return list(_with_retry(_work))
    except Exception:
        biz.detail(
            "ℹ️ 离线计数更新失败：无法更新离线任务的计数器。可能原因：数据库锁定或磁盘空间不足。影响：将返回默认计数 1，计数统计可能不准确",
            exc_info=True,
        )
        return [1] * len(keys)


def offline_seen_decr(keys: List[str], *, now: float) -> None:
    """Roll back a previously-bumped seen counter (best-effort).

    Used when a submit that already bumped the counter fails: without this,
    a failed link's count stays inflated and its retry gets wrongly skipped
    as a duplicate. Decrement never goes below zero; a row reaching 0 is
    deleted so a fresh retry is treated as a first submit.
    """
    if not keys:
        return

    uniq = _normalize_unique_keys(keys)
    if not uniq:
        return

    def _work(c: sqlite3.Connection) -> None:
        existing = _load_seen_counts(c, uniq)
        to_update: list[tuple] = []
        to_delete: list[tuple] = []
        for key in uniq:
            old = int(existing.get(key) or 0)
            if old <= 0:
                continue
            new = old - 1
            if new <= 0:
                to_delete.append((key,))
            else:
                to_update.append((new, float(now), key))
        _write_seen_updates(c, to_update)
        if to_delete:
            c.executemany("DELETE FROM offline_seen WHERE k=?", to_delete)

    try:
        _with_retry(_work)
    except Exception:
        biz.detail(
            "ℹ️ 离线计数回退失败：无法回退失败链接的提交计数。可能原因：数据库锁定或磁盘 I/O 错误。影响：该失败链接的重试可能被误判为重复并跳过，可稍后重发",
            exc_info=True,
        )


def create_pending_offline_dup(
    *,
    chat_id: int,
    user_id: int,
    url: str,
    key: str,
    cnt: int,
    wp_path_id: Optional[int] = None,
) -> str:
    """Create a pending 'dup decision' row and return token."""
    token = uuid.uuid4().hex[:16]
    created_at = int(time.time())

    def _work(c: sqlite3.Connection) -> None:
        try:
            c.execute(
                "INSERT INTO pending_offline_dup(token, chat_id, user_id, url, k, wp_path_id, cnt, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    token,
                    int(chat_id or 0),
                    int(user_id or 0),
                    str(url or ""),
                    str(key or ""),
                    int(wp_path_id) if wp_path_id is not None else None,
                    int(cnt or 0),
                    created_at,
                ),
            )
        except sqlite3.OperationalError as e:
            if _is_locked_error(e):
                raise
            c.execute(
                "INSERT INTO pending_offline_dup(token, chat_id, user_id, url, key, cnt, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (
                    token,
                    int(chat_id or 0),
                    int(user_id or 0),
                    str(url or ""),
                    str(key or ""),
                    int(cnt or 0),
                    created_at,
                ),
            )

    _with_retry(_work)
    return token


def get_pending_offline_dup(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    c = _conn()
    try:
        row = c.execute(
            "SELECT token, chat_id, user_id, url, k, wp_path_id, cnt, created_at FROM pending_offline_dup WHERE token=?",
            (token,),
        ).fetchone()
        if not row:
            return None
        return {
            "token": row[0],
            "chat_id": int(row[1]),
            "user_id": int(row[2]),
            "url": row[3],
            "key": row[4],
            "wp_path_id": row[5],
            "cnt": int(row[6] or 0),
            "created_at": int(row[7] or 0),
        }
    finally:
        _release_conn(c)


def delete_pending_offline_dup(token: str) -> None:
    if not token:
        return

    def _work(c):
        c.execute("DELETE FROM pending_offline_dup WHERE token=?", (str(token),))
        return True

    try:
        _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 删除待处理离线重复项失败：无法从数据库中删除指定的待处理记录。"
            "可能原因：数据库锁定或记录不存在。"
            "影响：该记录将保留，可能导致用户重复看到确认提示",
            令牌=token,
            错误=str(e),
        )
        return


def cleanup_pending_offline_dup(max_age_seconds: int = 1800) -> int:
    now = int(time.time())
    cutoff = now - int(max_age_seconds)

    def _work(c):
        cur = c.execute("DELETE FROM pending_offline_dup WHERE created_at < ?", (int(cutoff),))
        try:
            return int(cur.rowcount or 0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail(
                "ℹ️ 清理过期离线重复项时获取行数失败：无法获取删除操作影响的行数。"
                "可能原因：数据库驱动返回了非预期的结果。"
                "影响：将返回 0，但清理操作可能已成功执行",
                错误=str(e),
            )
            return 0

    try:
        return int(_with_retry(_work) or 0)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 清理过期离线重复项失败：无法删除过期的待处理记录。可能原因：数据库锁定或磁盘 I/O 错误。影响：过期记录将保留，下次清理时重试",
            错误=str(e),
        )
        return 0
