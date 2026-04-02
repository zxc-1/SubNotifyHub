from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow


def test_shadow_store_auto_migrates_legacy_schema(tmp_path) -> None:
    db_path = tmp_path / "legacy_shadow.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE webhook_outbox_shadow (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                created_ts INTEGER NOT NULL,
                source TEXT NOT NULL,
                trace_id TEXT,
                event_name TEXT,
                dedup_key TEXT,
                item_id TEXT,
                item_name TEXT,
                ingest_status TEXT NOT NULL,
                enqueue_ok INTEGER NOT NULL DEFAULT 0,
                reason TEXT,
                payload_json TEXT,
                payload_bytes INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        conn.execute(
            """
            INSERT INTO webhook_outbox_shadow (
                created_at, created_ts, source, trace_id, event_name, dedup_key,
                item_id, item_name, ingest_status, enqueue_ok, reason, payload_json, payload_bytes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "2026-03-20T00:00:00+00:00",
                1760000000,
                "emby",
                "trace-legacy",
                "library.new",
                "dk-legacy",
                "legacy-1",
                "Legacy",
                "ACCEPTED",
                1,
                "",
                '{"Event":"library.new","Item":{"Id":"legacy-1"}}',
                64,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)
    summary = store.summarize()

    conn2 = sqlite3.connect(str(db_path))
    try:
        cols = {str(r[1]) for r in conn2.execute("PRAGMA table_info(webhook_outbox_shadow)").fetchall()}
        row = conn2.execute("SELECT replay_status, replay_attempts, replay_updated_at FROM webhook_outbox_shadow ORDER BY id ASC LIMIT 1").fetchone()
    finally:
        conn2.close()
        store.close()

    assert "replay_status" in cols
    assert "replay_attempts" in cols
    assert "replay_last_error" in cols
    assert "replay_updated_at" in cols
    assert "replay_processed_at" in cols

    assert row is not None
    assert row[0] == "sent"
    assert int(row[1] or 0) == 0
    assert str(row[2] or "") != ""
    assert int(summary.get("by_replay_status", {}).get("sent", 0)) >= 1
