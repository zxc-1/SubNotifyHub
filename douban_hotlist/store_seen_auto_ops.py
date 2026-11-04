from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Set

from .store_shared import _db, _now, biz, init_db

_LAST_SEEN_GC_TS: float = 0.0

# 这些来源写入的「已见」是有意不自动建订阅的：订阅时的基线、手动补抓已处理过、暂停期间看到的。
# 轮询的「补漏」只针对其余来源里已见却从没尝试过的条目（例如上次轮询中途中断）。
NO_CATCH_UP_SEEN_SOURCES = ("baseline", "baseline_poll", "backfill", "paused")


def get_seen_in_bulk(*, list_key: str, chat_ids: Iterable[int], subject_ids: Iterable[str]) -> Dict[int, Set[str]]:
    """Return seen subsets for multiple subscribers."""
    return _seen_in_bulk(list_key=list_key, chat_ids=chat_ids, subject_ids=subject_ids, sources=())


def get_seen_without_catch_up_bulk(*, list_key: str, chat_ids: Iterable[int], subject_ids: Iterable[str]) -> Dict[int, Set[str]]:
    """已见、但来源属于 NO_CATCH_UP_SEEN_SOURCES 的条目（按订阅者分组）：轮询不为它们补建订阅。"""
    return _seen_in_bulk(list_key=list_key, chat_ids=chat_ids, subject_ids=subject_ids, sources=NO_CATCH_UP_SEEN_SOURCES)


def _seen_in_bulk(*, list_key: str, chat_ids: Iterable[int], subject_ids: Iterable[str], sources: tuple[str, ...]) -> Dict[int, Set[str]]:
    init_db()
    lk = str(list_key or "").strip()
    cids = [int(x) for x in (chat_ids or []) if int(x or 0)]
    sids = [str(x).strip() for x in (subject_ids or []) if str(x).strip()]
    if not lk or not cids or not sids:
        return {cid: set() for cid in cids}

    out: Dict[int, Set[str]] = {cid: set() for cid in cids}
    cid_chunk = 100
    sid_chunk = 300
    source_clause = f" AND source IN ({','.join(['?'] * len(sources))})" if sources else ""

    def _chunked(seq, size):
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    for cpart in _chunked(cids, cid_chunk):
        cqs = ",".join(["?"] * len(cpart))
        for spart in _chunked(sids, sid_chunk):
            sqs = ",".join(["?"] * len(spart))

            def _r(c, *, _cqs: str = cqs, _sqs: str = sqs, _cpart=cpart, _spart=spart):
                return c.execute(
                    f"""
                    SELECT chat_id, subject_id
                    FROM douban_hotlist_seen
                    WHERE list_key=? AND chat_id IN ({_cqs}) AND subject_id IN ({_sqs}){source_clause}
                    """,
                    [lk, *_cpart, *_spart, *sources],
                ).fetchall()

            rows = _db._with_retry(_r, retries=2) or []
            for row in rows:
                try:
                    cid = int(row[0] or 0)
                    sid = str(row[1] or "").strip()
                    if cid and sid:
                        out.setdefault(cid, set()).add(sid)
                except (ValueError, TypeError, IndexError) as e:
                    biz.detail("批量已见集合解析失败，已跳过", row=str(row), 错误=type(e).__name__)

    return out


def list_seen_by_source(*, chat_id: int, list_key: str, source: str) -> list[str]:
    """这个订阅里来源为 source 的已见条目，例如暂停期间看到的（source="paused"）。"""
    init_db()
    lk = str(list_key or "").strip()
    src = str(source or "")[:32]
    if not lk or not src:
        return []

    def _r(c):
        return c.execute(
            "SELECT subject_id FROM douban_hotlist_seen WHERE chat_id=? AND list_key=? AND source=?",
            (int(chat_id), lk, src),
        ).fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    return [str(row[0]).strip() for row in rows if row and str(row[0] or "").strip()]


def get_seen_in(*, chat_id: int, list_key: str, subject_ids: Iterable[str]) -> Set[str]:
    """Return the subset of subject_ids that are already seen for this subscriber."""
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return set()
    ids = [str(x).strip() for x in (subject_ids or []) if str(x).strip()]
    if not ids:
        return set()

    out: Set[str] = set()

    def _chunk(lst: list[str], size: int = 400) -> Iterable[list[str]]:
        for i in range(0, len(lst), size):
            yield lst[i : i + size]

    def _r(c, chunk_ids: list[str]):
        qs = ",".join(["?"] * len(chunk_ids))
        sql = f"SELECT subject_id FROM douban_hotlist_seen WHERE chat_id=? AND list_key=? AND subject_id IN ({qs})"
        return c.execute(sql, [int(chat_id), lk, *chunk_ids]).fetchall()

    try:
        for chunk_ids in _chunk(ids):
            rows = _db._with_retry(lambda c, _ch=chunk_ids: _r(c, _ch), retries=2) or []
            for row in rows:
                if row and row[0]:
                    out.add(str(row[0]))
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail("已见集合查询失败，返回空集合", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
        return set()

    return out


def add_seen_many(*, chat_id: int, list_key: str, subject_ids: Iterable[str], source: str = "") -> int:
    """Insert subject_ids into seen set (idempotent). Returns inserted count (best-effort)."""
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return 0
    ids = [str(x).strip() for x in (subject_ids or []) if str(x).strip()]
    if not ids:
        return 0
    ts = _now()
    src = str(source or "")[:32]

    def _w(c):
        try:
            before_insert = int(c.total_changes or 0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail("插入前变更计数获取失败，返回 0", 错误=type(e).__name__)
            before_insert = 0
        c.executemany(
            "INSERT OR IGNORE INTO douban_hotlist_seen(chat_id, list_key, subject_id, first_seen_ts, source) VALUES(?,?,?,?,?)",
            [(int(chat_id), lk, sid, ts, src) for sid in ids],
        )
        try:
            inserted_delta = max(0, int(c.total_changes or 0) - before_insert)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail("插入后变更计数获取失败，返回 0", 错误=type(e).__name__)
            inserted_delta = 0

        try:
            from settings.runtime import get_settings

            s = get_settings()

            global _LAST_SEEN_GC_TS
            gc_interval = float(getattr(s, "HOTLIST_SEEN_GC_INTERVAL_SEC", 3600) or 3600)
            ttl_days = int(getattr(s, "HOTLIST_SEEN_TTL_DAYS", getattr(s, "HOTLIST_DEDUP_TTL_DAYS", 60)) or 60)
            if ttl_days > 0 and (ts - _LAST_SEEN_GC_TS) >= max(30.0, gc_interval):
                cutoff = ts - float(ttl_days * 24 * 3600)
                c.execute(
                    "DELETE FROM douban_hotlist_seen WHERE first_seen_ts IS NOT NULL AND first_seen_ts < ?",
                    (cutoff,),
                )
                _LAST_SEEN_GC_TS = ts

            max_per = int(getattr(s, "HOTLIST_SEEN_MAX_PER_SUB", 20000) or 20000)
            if max_per > 0:
                c.execute(
                    """
                    DELETE FROM douban_hotlist_seen
                    WHERE rowid IN (
                        SELECT rowid
                        FROM douban_hotlist_seen
                        WHERE chat_id=? AND list_key=?
                        ORDER BY COALESCE(first_seen_ts, 0) DESC
                        LIMIT -1 OFFSET ?
                    )
                    """,
                    (int(chat_id), lk, max_per),
                )
        except (ValueError, TypeError, AttributeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：已见记录清理失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                list_key=lk,
                错误=type(e).__name__,
            )

        return inserted_delta

    try:
        return int(_db._with_retry(_w, retries=2) or 0)
    except (ValueError, TypeError) as e:
        biz.detail("已见记录添加失败，返回 0", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
        return 0


def get_auto_state_bulk(*, list_key: str, subject_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """Bulk read auto-create attempt state."""
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return {}
    ids = [str(x).strip() for x in (subject_ids or []) if str(x).strip()]
    if not ids:
        return {}

    out: Dict[str, Dict[str, Any]] = {}

    def _chunk(lst: list[str], size: int = 400):
        for i in range(0, len(lst), size):
            yield lst[i : i + size]

    def _r(c, chunk_ids: list[str]):
        qs = ",".join(["?"] * len(chunk_ids))
        sql = f"""
        SELECT subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
        FROM douban_hotlist_auto_state_v2
        WHERE list_key=? AND subject_id IN ({qs})
        """
        return c.execute(sql, [lk, *chunk_ids]).fetchall()

    try:
        for chunk_ids in _chunk(ids):
            rows = _db._with_retry(lambda c, _ch=chunk_ids: _r(c, _ch), retries=2) or []
            for row in rows:
                try:
                    sid = str(row[0] or "").strip()
                    if not sid:
                        continue
                    pref = str(row[1] or "").strip().lower()
                    out[f"{sid}::{pref}"] = {
                        "last_try_ts": float(row[2]) if row[2] is not None else None,
                        "attempt_count": int(row[3] or 0),
                        "last_ok": bool(int(row[4] or 0)),
                        "last_reason": str(row[5] or "").strip(),
                        "next_retry_ts": float(row[6]) if row[6] is not None else None,
                    }
                except Exception as e:
                    biz.detail("auto_state 解析失败，已跳过", row=str(row), 错误=type(e).__name__)
                    continue
    except Exception as e:
        biz.detail("auto_state 批量读取失败", list_key=lk, 错误=type(e).__name__)
        return {}

    return out


def upsert_auto_state(
    *,
    list_key: str,
    subject_id: str,
    prefer_media_type: str = "",
    ok: bool,
    reason: str = "",
) -> None:
    """Upsert auto-create attempt state for (list_key, subject_id, prefer_media_type)."""
    init_db()
    lk = str(list_key or "").strip()
    sid = str(subject_id or "").strip()
    pref = str(prefer_media_type or "").strip().lower()
    if not lk or not sid:
        return

    ts = _now()
    rs = str(reason or "")[:200]
    ok_i = 1 if ok else 0

    def _compute_next_retry_ts(*, attempt_count: int) -> Optional[float]:
        if ok:
            return None
        try:
            from settings.runtime import get_settings

            s = get_settings()
            rlow = str(rs or "").lower()
            if rlow.startswith("exception") or rlow.startswith("mediahelp_failed:exception") or rlow.startswith("mediahelp_failed:timeout"):
                base = float(getattr(s, "HOTLIST_AUTO_RETRY_BASE_SEC", 1800) or 1800)
            elif rlow in ("no_tmdb", "no_imdb_no_title_match"):
                base = float(getattr(s, "HOTLIST_AUTO_RETRY_BASE_NO_MATCH_SEC", 21600) or 21600)
            else:
                base = float(getattr(s, "HOTLIST_AUTO_RETRY_BASE_OTHER_SEC", 7200) or 7200)
            cap = float(getattr(s, "HOTLIST_AUTO_RETRY_CAP_SEC", 604800) or 604800)
            mult = 2 ** max(0, min(6, int(attempt_count) - 1))
            wait = min(cap, base * mult)
            return float(ts + wait)
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：_compute_next_retry_ts 内部发生异常，已降级继续（不影响主流程）。"
                "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                key="ignored:_compute_next_retry_ts",
                site="_compute_next_retry_ts",
                exc_info=True,
            )
            return None

    def _w(c):
        row = c.execute(
            "SELECT attempt_count FROM douban_hotlist_auto_state_v2 WHERE list_key=? AND subject_id=? AND prefer_media_type=? LIMIT 1",
            (lk, sid, pref),
        ).fetchone()
        cur_n = int(row[0] or 0) if row else 0
        n2 = cur_n + 1
        next_retry_ts = _compute_next_retry_ts(attempt_count=n2)
        c.execute(
            """
            INSERT INTO douban_hotlist_auto_state_v2(
                list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
            )
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(list_key, subject_id, prefer_media_type) DO UPDATE SET
                last_try_ts=excluded.last_try_ts,
                attempt_count=excluded.attempt_count,
                last_ok=excluded.last_ok,
                last_reason=excluded.last_reason,
                next_retry_ts=excluded.next_retry_ts
            """,
            (lk, sid, pref, ts, n2, ok_i, rs, next_retry_ts),
        )

    try:
        _db._with_retry(_w, retries=2)
    except Exception as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：auto_state 写入失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            list_key=lk,
            subject_id=sid,
            错误=type(e).__name__,
        )


def seen_any(*, chat_id: int, list_key: str) -> bool:
    """Whether this subscription has any seen rows (fast existence check)."""
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return False

    def _r(c):
        row = c.execute(
            "SELECT 1 FROM douban_hotlist_seen WHERE chat_id=? AND list_key=? LIMIT 1",
            (int(chat_id), lk),
        ).fetchone()
        return bool(row)

    try:
        return bool(_db._with_retry(_r, retries=1))
    except (ValueError, TypeError) as e:
        biz.detail("已见检查失败，返回 False", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
        return False
