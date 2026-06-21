from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow


def test_shadow_store_disabled_when_false_string_configured(tmp_path) -> None:
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED="false",
        WEBHOOK_OUTBOX_DB_PATH=str(tmp_path / "webhook_shadow_disabled.db"),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )

    store = SQLiteWebhookOutboxShadow(settings=settings)

    assert store.enabled is False
    store.close()


def test_shadow_store_creates_table_and_inserts_row(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x1", "Name": "Demo"}},
            dedup_key="dk-1",
            item_id="x1",
            item_name="Demo",
            ingest_status="ACCEPTED",
            enqueue_ok=True,
            reason="",
            trace_id="trace-1",
            source="emby",
            event_name="library.new",
        )
    )

    assert ok is True
    assert db_path.exists()

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            """
            SELECT item_id, ingest_status, enqueue_ok, dedup_key, source, event_name,
                   replay_status, replay_attempts
            FROM webhook_outbox_shadow
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
    finally:
        conn.close()
        store.close()

    assert row is not None
    assert row[0] == "x1"
    assert row[1] == "ACCEPTED"
    assert row[2] == 1
    assert row[3] == "dk-1"
    assert row[4] == "emby"
    assert row[5] == "library.new"
    assert row[6] == "sent"
    assert row[7] == 0


def test_shadow_store_replay_mark_failed_updates_status(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_replay.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    # queue_full should remain pending for replay.
    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x2", "Name": "NeedReplay"}},
            dedup_key="dk-2",
            item_id="x2",
            item_name="NeedReplay",
            ingest_status="QUEUE_FULL",
            enqueue_ok=False,
            reason="queue_full_timeout",
            trace_id="trace-2",
            source="emby",
            event_name="library.new",
        )
    )
    assert ok is True

    pending_rows = store.list_for_replay(limit=10, statuses=("pending",))
    assert len(pending_rows) == 1
    row_id = int(pending_rows[0]["id"])
    assert pending_rows[0]["replay_status"] == "pending"
    assert int(pending_rows[0]["replay_attempts"]) == 0

    marked = store.mark_replay_result(row_id=row_id, sent=False, error="http_503:QUEUE_FULL")
    assert marked is True

    failed_rows = store.list_for_replay(limit=10, statuses=("failed",))
    assert len(failed_rows) == 1
    assert int(failed_rows[0]["id"]) == row_id
    assert failed_rows[0]["replay_status"] == "failed"
    assert int(failed_rows[0]["replay_attempts"]) == 1
    assert "http_503" in str(failed_rows[0]["replay_last_error"])
    store.close()


def test_shadow_store_claim_for_replay_claims_once(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_claim.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x3", "Name": "ClaimMe"}},
            dedup_key="dk-3",
            item_id="x3",
            item_name="ClaimMe",
            ingest_status="QUEUE_FULL",
            enqueue_ok=False,
            reason="queue_full_timeout",
            trace_id="trace-3",
            source="emby",
            event_name="library.new",
        )
    )
    assert ok is True

    claimed_once = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert len(claimed_once) == 1
    row_id = int(claimed_once[0]["id"])
    assert claimed_once[0]["replay_status"] == "inflight"

    claimed_twice = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert claimed_twice == []

    marked = store.mark_replay_result(row_id=row_id, sent=True)
    assert marked is True

    sent_rows = store.list_for_replay(limit=10, statuses=("sent",))
    assert len(sent_rows) == 1
    assert int(sent_rows[0]["id"]) == row_id
    assert sent_rows[0]["replay_status"] == "sent"
    assert int(sent_rows[0]["replay_attempts"]) == 1
    store.close()


def test_shadow_store_claim_for_replay_respects_max_attempts(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_claim_attempts.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    for idx in (1, 2):
        ok = asyncio.run(
            store.record_ingest_async(
                payload={"Event": "library.new", "Item": {"Id": f"am{idx}", "Name": f"Attempt-{idx}"}},
                dedup_key=f"dk-am-{idx}",
                item_id=f"am{idx}",
                item_name=f"Attempt-{idx}",
                ingest_status="QUEUE_FULL",
                enqueue_ok=False,
                reason="queue_full_timeout",
                trace_id=f"trace-am-{idx}",
                source="emby",
                event_name="library.new",
            )
        )
        assert ok is True

    pending_rows = store.list_for_replay(limit=10, statuses=("pending",))
    assert len(pending_rows) == 2
    high_attempt_id = int(pending_rows[1]["id"])

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE webhook_outbox_shadow SET replay_attempts = ? WHERE id = ?",
            (5, high_attempt_id),
        )
        conn.commit()
    finally:
        conn.close()

    claimed = store.claim_for_replay(limit=10, statuses=("pending", "failed"), max_attempts=5)
    assert len(claimed) == 1
    assert int(claimed[0]["id"]) != high_attempt_id
    assert claimed[0]["replay_status"] == "inflight"

    remained_pending = store.list_for_replay(limit=10, statuses=("pending",))
    assert len(remained_pending) == 1
    assert int(remained_pending[0]["id"]) == high_attempt_id
    store.close()


def test_shadow_store_requeue_stale_inflight(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_requeue.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x4", "Name": "Inflight"}},
            dedup_key="dk-4",
            item_id="x4",
            item_name="Inflight",
            ingest_status="QUEUE_FULL",
            enqueue_ok=False,
            reason="queue_full_timeout",
            trace_id="trace-4",
            source="emby",
            event_name="library.new",
        )
    )
    assert ok is True

    claimed = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert len(claimed) == 1
    row_id = int(claimed[0]["id"])

    # Newly claimed row should not be requeued with large threshold.
    untouched = store.requeue_stale_inflight(older_than_seconds=3600)
    assert untouched == 0

    # Make row stale manually and verify it can be requeued.
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE webhook_outbox_shadow SET replay_updated_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", row_id),
        )
        conn.commit()
    finally:
        conn.close()

    moved = store.requeue_stale_inflight(older_than_seconds=1, to_status="failed", reason="stale_inflight")
    assert moved == 1

    failed_rows = store.list_for_replay(limit=10, statuses=("failed",))
    assert len(failed_rows) == 1
    assert int(failed_rows[0]["id"]) == row_id
    assert failed_rows[0]["replay_status"] == "failed"
    assert "stale_inflight" in str(failed_rows[0]["replay_last_error"])
    store.close()


def test_shadow_store_requeue_stale_inflight_to_pending(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_requeue_pending.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x5", "Name": "InflightToPending"}},
            dedup_key="dk-5",
            item_id="x5",
            item_name="InflightToPending",
            ingest_status="QUEUE_FULL",
            enqueue_ok=False,
            reason="queue_full_timeout",
            trace_id="trace-5",
            source="emby",
            event_name="library.new",
        )
    )
    assert ok is True

    claimed = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert len(claimed) == 1
    row_id = int(claimed[0]["id"])

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE webhook_outbox_shadow SET replay_updated_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", row_id),
        )
        conn.commit()
    finally:
        conn.close()

    moved = store.requeue_stale_inflight(older_than_seconds=1, to_status="pending", reason="stale_inflight_pending")
    assert moved == 1

    pending_rows = store.list_for_replay(limit=10, statuses=("pending",))
    assert len(pending_rows) == 1
    assert int(pending_rows[0]["id"]) == row_id
    assert pending_rows[0]["replay_status"] == "pending"
    assert str(pending_rows[0]["replay_last_error"] or "") == ""
    assert str(pending_rows[0]["replay_processed_at"] or "") == ""
    store.close()


def test_shadow_store_count_stale_inflight(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_count_stale.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    ok = asyncio.run(
        store.record_ingest_async(
            payload={"Event": "library.new", "Item": {"Id": "x6", "Name": "CountStale"}},
            dedup_key="dk-6",
            item_id="x6",
            item_name="CountStale",
            ingest_status="QUEUE_FULL",
            enqueue_ok=False,
            reason="queue_full_timeout",
            trace_id="trace-6",
            source="emby",
            event_name="library.new",
        )
    )
    assert ok is True

    claimed = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert len(claimed) == 1
    row_id = int(claimed[0]["id"])

    # Fresh inflight should not be stale under high threshold.
    fresh_count = store.count_stale_inflight(older_than_seconds=3600)
    assert fresh_count == 0

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE webhook_outbox_shadow SET replay_updated_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", row_id),
        )
        conn.commit()
    finally:
        conn.close()

    stale_count = store.count_stale_inflight(older_than_seconds=1)
    assert stale_count == 1
    store.close()


def test_shadow_store_requeue_stale_inflight_with_max_rows_batches(tmp_path) -> None:
    db_path = tmp_path / "webhook_shadow_requeue_batches.db"
    settings = SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=str(db_path),
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=16 * 1024,
        TG_BOT_DB_PATH=str(tmp_path / "fallback.db"),
    )
    store = SQLiteWebhookOutboxShadow(settings=settings)

    for idx in (1, 2):
        ok = asyncio.run(
            store.record_ingest_async(
                payload={"Event": "library.new", "Item": {"Id": f"bx{idx}", "Name": f"Batch-{idx}"}},
                dedup_key=f"dk-bx-{idx}",
                item_id=f"bx{idx}",
                item_name=f"Batch-{idx}",
                ingest_status="QUEUE_FULL",
                enqueue_ok=False,
                reason="queue_full_timeout",
                trace_id=f"trace-bx-{idx}",
                source="emby",
                event_name="library.new",
            )
        )
        assert ok is True

    claimed = store.claim_for_replay(limit=10, statuses=("pending", "failed"))
    assert len(claimed) == 2
    ids = [int(r["id"]) for r in claimed]

    conn = sqlite3.connect(str(db_path))
    try:
        for rid in ids:
            conn.execute(
                "UPDATE webhook_outbox_shadow SET replay_updated_at = ? WHERE id = ?",
                ("2000-01-01T00:00:00+00:00", rid),
            )
        conn.commit()
    finally:
        conn.close()

    moved_first = store.requeue_stale_inflight(
        older_than_seconds=1,
        to_status="failed",
        reason="stale_batch_test",
        max_rows=1,
    )
    assert moved_first == 1
    assert store.count_stale_inflight(older_than_seconds=1) == 1

    moved_second = store.requeue_stale_inflight(
        older_than_seconds=1,
        to_status="failed",
        reason="stale_batch_test",
        max_rows=1,
    )
    assert moved_second == 1
    assert store.count_stale_inflight(older_than_seconds=1) == 0
    store.close()
