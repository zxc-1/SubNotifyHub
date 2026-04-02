from __future__ import annotations

from typing import Dict, Iterable, Set

from .store_shared import _db, _now, biz, init_db

_LAST_IGNORE_GC_TS: float = 0.0


def add_ignore(*, chat_id: int, list_key: str, subject_id: str) -> None:
    init_db()
    lk = str(list_key or "").strip()
    sid = str(subject_id or "").strip()
    if not lk or not sid:
        return
    ts = _now()

    def _w(c):
        c.execute(
            "INSERT OR IGNORE INTO douban_hotlist_ignore(chat_id, list_key, subject_id, created_ts) VALUES(?,?,?,?)",
            (int(chat_id), lk, sid, ts),
        )

        try:
            from settings.runtime import get_settings

            s = get_settings()

            global _LAST_IGNORE_GC_TS
            gc_interval = float(getattr(s, "HOTLIST_IGNORE_GC_INTERVAL_SEC", 3600) or 3600)
            ttl_days = int(getattr(s, "HOTLIST_IGNORE_TTL_DAYS", 180) or 180)
            if ttl_days > 0 and (ts - _LAST_IGNORE_GC_TS) >= max(30.0, gc_interval):
                cutoff = ts - float(ttl_days * 24 * 3600)
                c.execute(
                    "DELETE FROM douban_hotlist_ignore WHERE created_ts IS NOT NULL AND created_ts < ?",
                    (cutoff,),
                )
                _LAST_IGNORE_GC_TS = ts

            max_per = int(getattr(s, "HOTLIST_IGNORE_MAX_PER_SUB", 5000) or 5000)
            if max_per > 0:
                c.execute(
                    """
                    DELETE FROM douban_hotlist_ignore
                    WHERE rowid IN (
                        SELECT rowid
                        FROM douban_hotlist_ignore
                        WHERE chat_id=? AND list_key=?
                        ORDER BY COALESCE(created_ts, 0) DESC
                        LIMIT -1 OFFSET ?
                    )
                    """,
                    (int(chat_id), lk, max_per),
                )
        except (ValueError, TypeError, AttributeError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：忽略列表清理失败，已忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                聊天ID=chat_id,
                list_key=lk,
                错误=type(e).__name__,
            )

    _db._with_retry(_w, retries=2)


def remove_ignore(*, chat_id: int, list_key: str, subject_id: str) -> None:
    init_db()
    lk = str(list_key or "").strip()
    sid = str(subject_id or "").strip()
    if not lk or not sid:
        return

    def _w(c):
        c.execute(
            "DELETE FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=? AND subject_id=?",
            (int(chat_id), lk, sid),
        )

    _db._with_retry(_w, retries=2)


def clear_ignores(*, chat_id: int, list_key: str) -> None:
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return

    def _w(c):
        c.execute("DELETE FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=?", (int(chat_id), lk))

    _db._with_retry(_w, retries=2)


def list_ignores(*, chat_id: int, list_key: str, limit: int = 200) -> list[str]:
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return []

    def _r(c):
        return c.execute(
            "SELECT subject_id FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=? ORDER BY created_ts DESC LIMIT ?",
            (int(chat_id), lk, int(limit or 200)),
        ).fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    return [str(r[0]) for r in rows if r and r[0]]


def get_ignore_set(*, chat_id: int, list_key: str) -> Set[str]:
    try:
        return set(list_ignores(chat_id=chat_id, list_key=list_key, limit=5000))
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail("忽略集合获取失败，返回空集合", 聊天ID=chat_id, list_key=list_key, 错误=type(e).__name__)
        return set()


def count_ignores(*, chat_id: int, list_key: str) -> int:
    init_db()
    lk = str(list_key or "").strip()
    if not lk:
        return 0

    def _r(c):
        row = c.execute(
            "SELECT COUNT(1) FROM douban_hotlist_ignore WHERE chat_id=? AND list_key=?",
            (int(chat_id), lk),
        ).fetchone()
        return int(row[0] or 0) if row else 0

    try:
        return int(_db._with_retry(_r, retries=2) or 0)
    except (ValueError, TypeError) as e:
        biz.detail("忽略数量统计失败，返回 0", 聊天ID=chat_id, list_key=lk, 错误=type(e).__name__)
        return 0


def count_ignores_bulk(*, pairs: list[tuple[int, str]]) -> Dict[str, int]:
    """Bulk ignore counts.

    Returns mapping key "<chat_id>::<list_key>" -> count.
    """
    init_db()
    if not pairs:
        return {}

    wanted = {(int(cid), str(lk or "").strip()) for cid, lk in pairs if int(cid or 0) and str(lk or "").strip()}
    if not wanted:
        return {}

    cids = sorted({cid for cid, _ in wanted})
    lks = sorted({lk for _, lk in wanted})
    out: Dict[str, int] = {f"{cid}::{lk}": 0 for (cid, lk) in wanted}

    cid_chunk = 200
    lk_chunk = 50

    def _chunked(seq, size):
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    for cpart in _chunked(cids, cid_chunk):
        cqs = ",".join(["?"] * len(cpart))
        for lpart in _chunked(lks, lk_chunk):
            lqs = ",".join(["?"] * len(lpart))

            def _r(c, *, _cqs: str = cqs, _lqs: str = lqs, _cpart=cpart, _lpart=lpart):
                return c.execute(
                    f"""
                    SELECT chat_id, list_key, COUNT(1)
                    FROM douban_hotlist_ignore
                    WHERE chat_id IN ({_cqs}) AND list_key IN ({_lqs})
                    GROUP BY chat_id, list_key
                    """,
                    [*_cpart, *_lpart],
                ).fetchall()

            rows = _db._with_retry(_r, retries=2) or []
            for row in rows:
                try:
                    cid = int(row[0] or 0)
                    lk = str(row[1] or "").strip()
                    if (cid, lk) in wanted:
                        out[f"{cid}::{lk}"] = int(row[2] or 0)
                except (ValueError, TypeError, IndexError) as e:
                    biz.detail("批量忽略数量解析失败，已跳过", row=str(row), 错误=type(e).__name__)
                    continue

    return out


def get_ignore_sets_bulk(*, list_key: str, chat_ids: Iterable[int]) -> Dict[int, Set[str]]:
    init_db()
    lk = str(list_key or "").strip()
    cids = [int(x) for x in (chat_ids or []) if int(x or 0)]
    if not lk or not cids:
        return {}

    out: Dict[int, Set[str]] = {cid: set() for cid in cids}
    chunk = 200

    def _chunked(seq, size):
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    for part in _chunked(cids, chunk):
        qs = ",".join(["?"] * len(part))

        def _r(c, *, _qs: str = qs, _part=part):
            return c.execute(
                f"SELECT chat_id, subject_id FROM douban_hotlist_ignore WHERE list_key=? AND chat_id IN ({_qs})",
                [lk, *_part],
            ).fetchall()

        rows = _db._with_retry(_r, retries=2) or []
        for row in rows:
            try:
                cid = int(row[0] or 0)
                sid = str(row[1] or "").strip()
                if cid and sid:
                    out.setdefault(cid, set()).add(sid)
            except (ValueError, TypeError, IndexError) as e:
                biz.detail("批量忽略集合解析失败，已跳过", row=str(row), 错误=type(e).__name__)

    return out
