"""Persisted TMDB blacklist and automatic-round history for hotlist subscriptions.

The two tables are created on first use rather than with the core schema: a deployment that never turns on
HOTLIST_AUTOMATION_ENABLED keeps the same tg_bot database as before.
"""

from __future__ import annotations

from typing import Any

from .store_shared import _db, _now, init_db

MEDIA_TYPES = ("movie", "tv")
RUN_HISTORY_LIMIT = 200
_RUN_FIELDS = (
    "run_id",
    "chat_id",
    "list_key",
    "source",
    "started_ts",
    "completed_ts",
    "fetched",
    "created_ok",
    "created_fail",
    "already_subscribed",
    "rule_rejected",
    "metadata_pending",
    "reason",
)
_TABLE_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_blacklist (
        media_type TEXT NOT NULL CHECK(media_type IN ('movie','tv')),
        tmdb_id INTEGER NOT NULL CHECK(tmdb_id > 0),
        title TEXT NOT NULL DEFAULT '',
        created_ts REAL,
        PRIMARY KEY(media_type, tmdb_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_runs (
        run_id TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        source TEXT NOT NULL,
        started_ts REAL,
        completed_ts REAL NOT NULL,
        fetched INTEGER NOT NULL DEFAULT 0,
        created_ok INTEGER NOT NULL DEFAULT 0,
        created_fail INTEGER NOT NULL DEFAULT 0,
        already_subscribed INTEGER NOT NULL DEFAULT 0,
        rule_rejected INTEGER NOT NULL DEFAULT 0,
        metadata_pending INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_runs_completed ON douban_hotlist_runs(completed_ts);",
)
_tables_ready_for: str | None = None


def _ensure_tables() -> None:
    global _tables_ready_for
    init_db()
    path = _db._db_path()
    if _tables_ready_for == path:
        return

    def _w(c):
        for statement in _TABLE_STATEMENTS:
            c.execute(statement)

    _db._with_retry(_w, retries=2)
    _tables_ready_for = path


def _check_identity(media_type: str, tmdb_id: int) -> tuple[str, int]:
    if media_type not in MEDIA_TYPES or type(tmdb_id) is not int or tmdb_id <= 0:
        raise ValueError("黑名单条目需要 movie/tv 类型和正整数 TMDB ID")
    return media_type, tmdb_id


def add_blacklist(*, media_type: str, tmdb_id: int, title: str = "") -> dict[str, Any]:
    _ensure_tables()
    media_type, tmdb_id = _check_identity(media_type, tmdb_id)
    entry = {"media_type": media_type, "tmdb_id": tmdb_id, "title": str(title or "").strip()[:512], "created_ts": _now()}

    def _w(c):
        c.execute(
            "INSERT INTO douban_hotlist_blacklist(media_type,tmdb_id,title,created_ts) VALUES(?,?,?,?) "
            "ON CONFLICT(media_type,tmdb_id) DO UPDATE SET title=excluded.title",
            (entry["media_type"], entry["tmdb_id"], entry["title"], entry["created_ts"]),
        )

    _db._with_retry(_w, retries=2)
    return entry


def remove_blacklist(*, media_type: str, tmdb_id: int) -> bool:
    _ensure_tables()
    media_type, tmdb_id = _check_identity(media_type, tmdb_id)

    def _w(c):
        return c.execute("DELETE FROM douban_hotlist_blacklist WHERE media_type=? AND tmdb_id=?", (media_type, tmdb_id)).rowcount

    return bool(_db._with_retry(_w, retries=2))


def list_blacklist() -> list[dict[str, Any]]:
    _ensure_tables()

    def _r(c):
        return c.execute("SELECT media_type,tmdb_id,title,created_ts FROM douban_hotlist_blacklist ORDER BY created_ts DESC,media_type,tmdb_id").fetchall()

    rows = _db._with_retry(_r, retries=2) or []
    return [{"media_type": row[0], "tmdb_id": int(row[1]), "title": row[2] or "", "created_ts": row[3]} for row in rows]


def is_blacklisted(*, media_type: str, tmdb_id: int) -> bool:
    _ensure_tables()

    def _r(c):
        return c.execute("SELECT 1 FROM douban_hotlist_blacklist WHERE media_type=? AND tmdb_id=?", (str(media_type), int(tmdb_id))).fetchone()

    return bool(_db._with_retry(_r, retries=2))


def record_run(run: dict[str, Any]) -> None:
    """Append one finished round and keep only the newest rounds."""
    _ensure_tables()
    values = tuple(run.get(field) for field in _RUN_FIELDS)

    def _w(c):
        c.execute(f"INSERT OR REPLACE INTO douban_hotlist_runs({','.join(_RUN_FIELDS)}) VALUES({','.join('?' * len(_RUN_FIELDS))})", values)
        c.execute(
            "DELETE FROM douban_hotlist_runs WHERE run_id NOT IN (SELECT run_id FROM douban_hotlist_runs ORDER BY completed_ts DESC,run_id DESC LIMIT ?)",
            (RUN_HISTORY_LIMIT,),
        )

    _db._with_retry(_w, retries=2)


def list_runs(*, limit: int = 50, offset: int = 0, list_key: str | None = None) -> dict[str, Any]:
    _ensure_tables()
    where, params = ("WHERE list_key=?", (list_key,)) if list_key else ("", ())

    def _r(c):
        total = c.execute(f"SELECT COUNT(1) FROM douban_hotlist_runs {where}", params).fetchone()[0]
        rows = c.execute(
            f"SELECT {','.join(_RUN_FIELDS)} FROM douban_hotlist_runs {where} ORDER BY completed_ts DESC,run_id DESC LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        ).fetchall()
        return total, rows

    total, rows = _db._with_retry(_r, retries=2)
    return {"items": [dict(zip(_RUN_FIELDS, row, strict=True)) for row in rows], "total": int(total)}


__all__ = ["add_blacklist", "is_blacklisted", "list_blacklist", "list_runs", "record_run", "remove_blacklist"]
