from __future__ import annotations

import sqlite3

from tg_bot.storage.tables import callback_tokens


def test_cleanup_expired_respects_limit(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE tg_callback_token (
            token TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            created_ts REAL NOT NULL,
            exp_ts REAL NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO tg_callback_token(token, payload_json, created_ts, exp_ts) VALUES(?,?,?,?)",
        [
            ("expired-1", "{}", 1.0, 10.0),
            ("expired-2", "{}", 1.0, 20.0),
            ("expired-3", "{}", 1.0, 30.0),
            ("live-1", "{}", 1.0, 100.0),
        ],
    )
    monkeypatch.setattr(callback_tokens, "init_db", lambda: None)
    monkeypatch.setattr(callback_tokens.time, "time", lambda: 50.0)

    def _with_retry(work, *, retries=2):  # type: ignore[no-untyped-def]
        del retries
        return work(conn)

    monkeypatch.setattr(callback_tokens._db, "_with_retry", _with_retry)

    deleted = callback_tokens.cleanup_expired(limit=2)

    remaining_expired = conn.execute("SELECT COUNT(*) FROM tg_callback_token WHERE exp_ts <= 50").fetchone()[0]
    remaining_live = conn.execute("SELECT COUNT(*) FROM tg_callback_token WHERE exp_ts > 50").fetchone()[0]
    assert deleted == 2
    assert remaining_expired == 1
    assert remaining_live == 1
