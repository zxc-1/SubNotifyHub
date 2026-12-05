from __future__ import annotations

import asyncio
import json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

import services.netdisk_rapid.models as rapid_models
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    BatchTaskRecord,
    LinkCacheRecord,
    MaterialCacheKey,
    MaterialCacheRecord,
    MaterialMode,
    ProofCacheKey,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TempResourceOwnerRecord,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.temporary_marker import TemporaryMark

pytestmark = pytest.mark.asyncio


def now() -> datetime:
    return datetime.now(UTC)


def make_task(task_id: str = "task-1", *, status: TaskStatus = TaskStatus.PENDING) -> TransferTaskRecord:
    ts = now()
    return TransferTaskRecord(
        task_id=task_id,
        source_type="share_url",
        provider="115_share",
        source_identity=f"source:{task_id}",
        source_path="/a.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=status,
        created_at=ts,
        updated_at=ts,
    )


async def persist_dirty_batch_payload(db_path, field: str, value) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    ts = now()
    await store.create_batch(BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts))
    payload = {
        "batch_id": "batch-1",
        "status": BatchStatus.RUNNING.value,
        "expansion_status": BatchExpansionStatus.RUNNING.value,
        "target_type": "115_normal",
        "target_cid": "0",
        "source_path": "/dir",
        "created_at": ts.isoformat(),
        "updated_at": ts.isoformat(),
        field: value,
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("batch", "batch-1", json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


async def persist_dirty_task_payload(db_path, field: str, value) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task("task-1"))
    payload = {
        **make_task("task-1").__dict__,
        "transfer_mode": TransferMode.REJECT.value,
        "material_mode": MaterialMode.REJECT.value,
        "source_stage": SourceStage.NONE.value,
        "status": TaskStatus.PENDING.value,
        "created_at": make_task("task-1").created_at.isoformat(),
        "updated_at": make_task("task-1").updated_at.isoformat(),
        field: value,
    }
    if field != "source_temp_resource_version":
        payload.pop("source_temp_resource_version", None)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("task", "task-1", json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


async def persist_dirty_material_payload(db_path, size) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    key = MaterialCacheKey("source-1", 0, "mtime")
    await store.save_material_record(MaterialCacheRecord(key, "A" * 40, "b" * 40, SourceStage.OPENLIST))
    payload = {
        "key": {"source_identity": "source-1", "size": size, "marker": "mtime"},
        "full_sha1": "A" * 40,
        "preid": "b" * 40,
        "source_stage": SourceStage.OPENLIST.value,
        "created_at": now().isoformat(),
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("material", json.dumps(["source-1", 0, "mtime"], ensure_ascii=False), json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


async def persist_dirty_temp_payload(db_path, field: str, value) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    ts = now()
    await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "tmp-1",
            "openlist_storage",
            "quark_share",
            "/mnt/tmp",
            None,
            "quark:qid",
            ts,
            "pending",
        )
    )
    payload = {
        "resource_id": "tmp-1",
        "resource_type": "openlist_storage",
        "provider": "quark_share",
        "mount_path": "/mnt/tmp",
        "file_id": None,
        "source_identity": "quark:qid",
        "expires_at": ts.isoformat(),
        "cleanup_status": "pending",
        "created_at": ts.isoformat(),
        "updated_at": ts.isoformat(),
        field: value,
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("temp_resource", "tmp-1", json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


async def persist_dirty_temp_owner_payload(db_path, active) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    ts = now()
    resource = TemporaryResourceRecord(
        "tmp-1",
        "openlist_storage",
        "quark_share",
        "/mnt/tmp",
        None,
        "quark:qid",
        ts - timedelta(seconds=1),
        "pending",
    )
    stored = await store.upsert_temp_resource(resource)
    await store.acquire_temp_resource("tmp-1", "task-1", ts + timedelta(minutes=5), stored.lifecycle_version)
    payload = {
        "resource_id": "tmp-1",
        "owner_id": "task-1",
        "lease_expires_at": (ts + timedelta(minutes=5)).isoformat(),
        "active": active,
        "created_at": ts.isoformat(),
        "updated_at": ts.isoformat(),
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("temp_owner", json.dumps(["tmp-1", "task-1"], ensure_ascii=False), json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


async def persist_dirty_link_payload(db_path, field: str, value) -> None:
    store = PersistentNetdiskRapidStore(db_path)
    await store.save_link_record(LinkCacheRecord("source-1", "https://download.example/a?token=secret", {"Authorization": "Bearer x"}))
    payload = {
        "source_identity": "source-1",
        "url": "[REDACTED_URL]",
        "headers": {},
        "created_at": now().isoformat(),
        field: value,
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("link", "source-1", json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path):
    if request.param == "memory":
        return AsyncInMemoryNetdiskRapidStore()
    return PersistentNetdiskRapidStore(tmp_path / "runtime.db")


async def test_create_update_task_and_attempts_are_stable_and_sanitized(store):
    record = make_task()
    await store.create_task(record)

    updated = await store.update_task(
        "task-1",
        TransferTaskPatch(status=TaskStatus.FAILED, error_code="X", error_message="Bearer secret-token", increment_run_no=False),
    )
    assert updated.task_id == "task-1"
    assert updated.run_no == 1
    assert updated.status is TaskStatus.FAILED
    assert "secret-token" not in (updated.error_message or "")

    retried = await store.update_task("task-1", TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
    assert retried.task_id == "task-1"
    assert retried.run_no == 2
    assert retried.error_code == "X"
    assert retried.error_message == updated.error_message

    cleared = await store.update_task("task-1", TransferTaskPatch(error_code=None, error_message=None))
    assert cleared.error_code is None
    assert cleared.error_message is None

    attempt = await store.append_attempt(
        "task-1",
        TransferAttemptRecord(TransferMode.REJECT, "ERR", "Cookie=UID=abc; https://download.example/a", phase="retry", run_no=2),
    )
    assert attempt.phase == "retry"
    assert attempt.run_no == 2
    assert "UID=abc" not in (attempt.error_message or "")
    assert "https://download.example" not in (attempt.error_message or "")
    assert (await store.list_attempts("task-1"))[0] == attempt


async def test_delete_task_removes_task_and_all_attempts(store):
    await store.create_task(make_task("task-delete", status=TaskStatus.FAILED))
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=1),
    )
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="retry", run_no=2),
    )

    await store.delete_task("task-delete")

    assert await store.get_task("task-delete") is None
    assert await store.list_attempts("task-delete") == ()


async def test_persistent_delete_survives_store_reopen(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task("task-delete", status=TaskStatus.FAILED))
    await store.append_attempt(
        "task-delete",
        TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=1),
    )

    await store.delete_task("task-delete")
    reopened = PersistentNetdiskRapidStore(db_path)

    assert await reopened.get_task("task-delete") is None
    assert await reopened.list_attempts("task-delete") == ()


async def test_openlist_transfer_binding_patch_round_trips(store):
    await store.create_task(make_task())

    updated = await store.update_task(
        "task-1",
        TransferTaskPatch(
            status=TaskStatus.MOVING,
            transfer_mode=rapid_models.TransferMode.OPENLIST_COPY,
            source_disposition=rapid_models.SourceDisposition.TEMPORARY_READONLY_MOUNT,
            source_temp_resource_id="openlist-dynamic:aliyun_share:resource-1",
            openlist_transfer_operation=rapid_models.OpenListTransferOperation.COPY,
            openlist_transfer_task_id="copy-1",
            openlist_transfer_source_path="/share/Movie.mkv",
            openlist_transfer_target_path="/115网盘/电影",
            openlist_transfer_retry_requested=True,
        ),
    )

    reopened = await store.get_task("task-1")
    assert reopened == updated
    assert reopened.source_disposition is rapid_models.SourceDisposition.TEMPORARY_READONLY_MOUNT
    assert reopened.source_temp_resource_id == "openlist-dynamic:aliyun_share:resource-1"
    assert reopened.openlist_transfer_operation is rapid_models.OpenListTransferOperation.COPY
    assert reopened.openlist_transfer_task_id == "copy-1"
    assert reopened.openlist_transfer_source_path == "/share/Movie.mkv"
    assert reopened.openlist_transfer_target_path == "/115网盘/电影"
    assert reopened.openlist_transfer_retry_requested is True


async def test_managed_batch_source_fields_round_trip(store):
    ts = now()
    batch = BatchTaskRecord(
        batch_id="batch-managed",
        status=BatchStatus.PENDING,
        expansion_status=BatchExpansionStatus.PENDING,
        target_type="115_normal",
        target_cid="0",
        source_path="/mount/Season",
        created_at=ts,
        updated_at=ts,
        provider="guangya_share",
        source_disposition=rapid_models.SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id="openlist-dynamic:guangya_share:hash",
    )

    await store.create_batch(batch)

    assert await store.get_batch(batch.batch_id) == batch


async def test_legacy_openlist_move_payload_migrates_to_generic_binding(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task())
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
            ("task", "task-1"),
        ).fetchone()
        payload = json.loads(row[0])
        for key in (
            "openlist_transfer_operation",
            "openlist_transfer_task_id",
            "openlist_transfer_source_path",
            "openlist_transfer_target_path",
            "openlist_transfer_retry_requested",
        ):
            payload.pop(key, None)
        payload.update(
            {
                "transfer_mode": TransferMode.OPENLIST_MOVE.value,
                "owned_temp_resource_id": "resource:quark",
                "openlist_move_task_id": "move-1",
                "openlist_move_source_path": "/夸克网盘/tmp/Movie.mkv",
                "openlist_move_target_path": "/115网盘/电影",
                "openlist_move_retry_requested": True,
            }
        )
        conn.execute(
            "UPDATE netdisk_rapid_kv SET payload = ? WHERE kind = ? AND key = ?",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True), "task", "task-1"),
        )

    reopened = await PersistentNetdiskRapidStore(db_path).get_task("task-1")

    assert reopened is not None
    assert reopened.source_disposition is rapid_models.SourceDisposition.OWNED_TEMPORARY
    assert reopened.source_temp_resource_id == "resource:quark"
    assert reopened.openlist_transfer_operation is rapid_models.OpenListTransferOperation.MOVE
    assert reopened.openlist_transfer_task_id == "move-1"
    assert reopened.openlist_transfer_source_path == "/夸克网盘/tmp/Movie.mkv"
    assert reopened.openlist_transfer_target_path == "/115网盘/电影"
    assert reopened.openlist_transfer_retry_requested is True


async def test_new_task_payload_omits_legacy_openlist_move_fields(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task())
    await store.update_task(
        "task-1",
        TransferTaskPatch(
            source_disposition=rapid_models.SourceDisposition.OWNED_TEMPORARY,
            source_temp_resource_id="resource:quark",
            openlist_transfer_operation=rapid_models.OpenListTransferOperation.MOVE,
            openlist_transfer_task_id="move-1",
            openlist_transfer_source_path="/夸克网盘/tmp/Movie.mkv",
            openlist_transfer_target_path="/115网盘/电影",
            openlist_transfer_retry_requested=True,
        ),
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
            ("task", "task-1"),
        ).fetchone()
    payload = json.loads(row[0])

    assert (
        not {
            "openlist_move_confirmed",
            "openlist_move_task_id",
            "openlist_move_source_path",
            "openlist_move_target_path",
            "openlist_move_retry_requested",
        }
        & payload.keys()
    )
    assert payload["openlist_transfer_task_id"] == "move-1"


async def test_list_tasks_uses_created_order_cursor_and_status(store):
    first = make_task("task-1", status=TaskStatus.SUCCESS)
    second = make_task("task-2", status=TaskStatus.FAILED)
    third = make_task("task-3", status=TaskStatus.SUCCESS)
    await store.create_task(first)
    await store.create_task(second)
    await store.create_task(third)

    page, cursor = await store.list_tasks(limit=2, cursor=None, status=None)
    assert [item.task_id for item in page] == ["task-1", "task-2"]
    assert cursor == "task-2"

    page, cursor = await store.list_tasks(limit=2, cursor=cursor, status=None)
    assert [item.task_id for item in page] == ["task-3"]
    assert cursor is None

    successes, cursor = await store.list_tasks(limit=1, cursor=None, status=TaskStatus.SUCCESS.value)
    assert [item.task_id for item in successes] == ["task-1"]
    assert cursor == "task-1"


async def test_list_tasks_treats_nonnumeric_limit_as_minimum_page_size(store):
    await store.create_task(make_task("task-1"))
    await store.create_task(make_task("task-2"))

    page, cursor = await store.list_tasks(limit="abc", cursor=None, status=None)

    assert [item.task_id for item in page] == ["task-1"]
    assert cursor == "task-1"


async def test_task_patch_ignores_boolean_progress_bytes(store):
    await store.create_task(make_task("task-1"))

    updated = await store.update_task("task-1", TransferTaskPatch(progress_bytes=True))

    assert updated.progress_bytes == 0


async def test_task_patch_ignores_boolean_total_bytes(store):
    await store.create_task(make_task("task-1"))

    updated = await store.update_task("task-1", TransferTaskPatch(total_bytes=True))

    assert updated.total_bytes == 0


async def test_batch_items_dedupe_counters_and_retry_reset(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    await store.upsert_batch_item(BatchItemRecord("batch-1", "source-a", "115_normal", "0", "/a", TaskStatus.SUCCESS, ts, ts, size=10))
    await store.upsert_batch_item(BatchItemRecord("batch-1", "source-b", "115_normal", "0", "/b", TaskStatus.FAILED, ts, ts, size=20))
    await store.upsert_batch_item(BatchItemRecord("batch-1", "source-c", "115_normal", "0", "/c", TaskStatus.SKIPPED, ts, ts, size=30))
    await store.upsert_batch_item(BatchItemRecord("batch-1", "source-b", "115_normal", "0", "/b2", TaskStatus.FAILED, ts, ts, size=25))

    items = await store.list_batch_items("batch-1")
    assert len(items) == 3
    assert next(item for item in items if item.source_identity == "source-b").source_path == "/b2"

    recomputed = await store.recompute_batch_counters("batch-1")
    assert recomputed.discovered_count == 3
    assert recomputed.success_count == 1
    assert recomputed.failed_count == 1
    assert recomputed.skipped_count == 1
    assert recomputed.total_bytes == 65

    await store.reset_retryable_batch_children("batch-1")
    statuses = {item.source_identity: item.status for item in await store.list_batch_items("batch-1")}
    assert statuses == {"source-a": TaskStatus.SUCCESS, "source-b": TaskStatus.PENDING, "source-c": TaskStatus.SKIPPED}


async def test_batch_counters_ignore_boolean_item_size(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)
    await store.upsert_batch_item(BatchItemRecord("batch-1", "source-bool", "115_normal", "0", "/bool", TaskStatus.SUCCESS, ts, ts, size=True))

    recomputed = await store.recompute_batch_counters("batch-1")

    assert recomputed.total_bytes == 0
    assert recomputed.processed_bytes == 0


async def test_persistent_batch_item_decode_ignores_boolean_size(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)
    payload = {
        "batch_id": "batch-1",
        "source_identity": "source-bool",
        "target_type": "115_normal",
        "target_cid": "0",
        "source_path": "/bool",
        "status": TaskStatus.SUCCESS.value,
        "created_at": ts.isoformat(),
        "updated_at": ts.isoformat(),
        "task_id": None,
        "size": True,
        "error_code": None,
        "error_message": None,
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            (
                "batch_item",
                json.dumps(["batch-1", "source-bool", "115_normal", "0"], ensure_ascii=False),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )

    (item,) = await PersistentNetdiskRapidStore(db_path).list_batch_items("batch-1")

    assert item.size == 0


async def test_list_tasks_ignores_unknown_fields_from_older_schema(tmp_path):
    # 旧版 runtime.db 可能存有当前 schema 已删除的字段。decode 必须丢弃未知字段、
    # 优雅降级，而不是抛 TypeError 让整个应用启动失败（resume_pending_and_interrupted）。
    db_path = tmp_path / "runtime.db"
    await persist_dirty_task_payload(db_path, "legacy_removed_field", "旧字段残留")

    page, _cursor = await PersistentNetdiskRapidStore(db_path).list_tasks(limit=10, cursor=None, status=None)

    assert [task.task_id for task in page] == ["task-1"]
    assert not hasattr(page[0], "legacy_removed_field")


async def test_batch_decode_ignores_unknown_fields_from_older_schema(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "legacy_removed_field", 123)

    batch = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert batch is not None
    assert batch.batch_id == "batch-1"


async def test_batch_patch_preserves_existing_error_when_error_fields_are_omitted(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)
    failed = await store.update_batch(
        "batch-1",
        BatchTaskPatch(status=BatchStatus.FAILED, error_code="BATCH_ERR", error_message="batch failed"),
    )

    retried = await store.update_batch("batch-1", BatchTaskPatch(status=BatchStatus.RUNNING, increment_run_no=True))

    assert retried.run_no == failed.run_no + 1
    assert retried.error_code == "BATCH_ERR"
    assert retried.error_message == "batch failed"

    cleared = await store.update_batch("batch-1", BatchTaskPatch(error_code=None, error_message=None))
    assert cleared.error_code is None
    assert cleared.error_message is None


async def test_batch_patch_ignores_boolean_total_bytes(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(total_bytes=True))

    assert updated.total_bytes == 0


async def test_batch_patch_ignores_boolean_processed_bytes(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(processed_bytes=True))

    assert updated.processed_bytes == 0


async def test_batch_patch_ignores_boolean_total_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(total_count=True))

    assert updated.total_count == 0


async def test_batch_patch_ignores_boolean_discovered_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(discovered_count=True))

    assert updated.discovered_count == 0


async def test_batch_patch_ignores_boolean_runnable_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(runnable_count=True))

    assert updated.runnable_count == 0


async def test_batch_patch_ignores_boolean_success_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(success_count=True))

    assert updated.success_count == 0


async def test_batch_patch_ignores_boolean_failed_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(failed_count=True))

    assert updated.failed_count == 0


async def test_batch_patch_ignores_boolean_skipped_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(skipped_count=True))

    assert updated.skipped_count == 0


async def test_batch_patch_ignores_boolean_running_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(running_count=True))

    assert updated.running_count == 0


async def test_batch_patch_ignores_boolean_cancelled_count(store):
    ts = now()
    batch = BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, "115_normal", "0", "/dir", ts, ts)
    await store.create_batch(batch)

    updated = await store.update_batch("batch-1", BatchTaskPatch(cancelled_count=True))

    assert updated.cancelled_count == 0


async def test_persistent_batch_decode_ignores_boolean_total_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "total_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.total_count == 0


async def test_persistent_batch_decode_ignores_boolean_discovered_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "discovered_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.discovered_count == 0


async def test_persistent_batch_decode_ignores_boolean_runnable_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "runnable_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.runnable_count == 0


async def test_persistent_batch_decode_ignores_boolean_success_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "success_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.success_count == 0


async def test_persistent_batch_decode_ignores_boolean_failed_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "failed_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.failed_count == 0


async def test_persistent_batch_decode_ignores_boolean_skipped_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "skipped_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.skipped_count == 0


async def test_persistent_batch_decode_ignores_boolean_running_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "running_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.running_count == 0


async def test_persistent_batch_decode_ignores_boolean_cancelled_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "cancelled_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.cancelled_count == 0


async def test_persistent_batch_decode_ignores_boolean_total_bytes(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "total_bytes", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.total_bytes == 0


async def test_persistent_batch_decode_ignores_boolean_processed_bytes(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_batch_payload(db_path, "processed_bytes", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_batch("batch-1")

    assert decoded.processed_bytes == 0


async def test_persistent_task_decode_ignores_boolean_progress_bytes(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_task_payload(db_path, "progress_bytes", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_task("task-1")

    assert decoded.progress_bytes == 0


async def test_persistent_task_decode_ignores_boolean_total_bytes(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_task_payload(db_path, "total_bytes", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_task("task-1")

    assert decoded.total_bytes == 0


async def test_persistent_material_decode_ignores_boolean_key_size(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_material_payload(db_path, True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_material_record(MaterialCacheKey("source-1", 0, "mtime"))

    assert decoded.key.size == 0


async def test_persistent_temp_decode_ignores_boolean_cleanup_attempt_count(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_temp_payload(db_path, "cleanup_attempt_count", True)

    decoded = await PersistentNetdiskRapidStore(db_path).get_temp_resource("tmp-1")

    assert decoded.cleanup_attempt_count == 0


async def test_persistent_temp_owner_decode_treats_false_string_as_inactive(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_temp_owner_payload(db_path, "false")

    due = await PersistentNetdiskRapidStore(db_path).list_due_temp_resources(now(), limit=10)

    assert [item.resource_id for item in due] == ["tmp-1"]


async def test_persistent_link_decode_treats_non_mapping_headers_as_empty(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_link_payload(db_path, "headers", "Authorization: Bearer x")

    decoded = await PersistentNetdiskRapidStore(db_path).get_link_record("source-1")

    assert decoded.headers == {}


async def test_persistent_task_decode_wraps_invalid_datetime(tmp_path):
    db_path = tmp_path / "runtime.db"
    await persist_dirty_task_payload(db_path, "created_at", "not-a-datetime")

    with pytest.raises(NetdiskRapidError) as exc_info:
        await PersistentNetdiskRapidStore(db_path).get_task("task-1")

    assert exc_info.value.code == "PERSISTENT_STATE_INVALID"


async def test_material_proof_link_and_temp_resource_contract(store):
    await store.save_material_record(MaterialCacheRecord(MaterialCacheKey("source-1", 10, "mtime"), "A" * 40, "b" * 40, SourceStage.OPENLIST))
    assert (await store.get_material_record(MaterialCacheKey("source-1", 10, "mtime"))).full_sha1 == "A" * 40

    await store.save_proof_record(ProofCacheKey("a" * 40, 10, "bytes=1-3"), "proof")
    assert await store.get_proof_record(ProofCacheKey("A" * 40, 10, "bytes=1-3")) == "proof"

    await store.save_link_record(LinkCacheRecord("source-1", "https://download.example/a?token=secret", {"Authorization": "Bearer x"}))
    link = await store.get_link_record("source-1")
    assert link.url == "[REDACTED_URL]"
    assert link.headers == {}
    assert link.url_hash
    assert link.headers_hash
    assert "token=secret" not in repr(link)
    assert "Bearer x" not in repr(link)

    resource = TemporaryResourceRecord(
        "tmp-1",
        "openlist_storage",
        "quark_share",
        "/mnt/tmp",
        None,
        "quark:qid",
        now() - timedelta(seconds=1),
        "pending",
    )
    stored = await store.upsert_temp_resource(resource)
    owner = await store.acquire_temp_resource("tmp-1", "task-1", now() + timedelta(minutes=5), stored.lifecycle_version)
    assert isinstance(owner, TempResourceOwnerRecord)
    assert await store.has_active_temp_resource_owner("tmp-1", "task-1", now()) is True
    assert await store.has_active_temp_resource_owner("tmp-1", "other-task", now()) is False
    assert await store.list_due_temp_resources(now(), limit=10) == ()

    await store.release_temp_resource_owner("tmp-1", "task-1", stored.lifecycle_version)
    assert await store.has_active_temp_resource_owner("tmp-1", "task-1", now()) is False
    assert [item.resource_id for item in await store.list_due_temp_resources(now(), limit=10)] == ["tmp-1"]
    failed_claim = await store.claim_temp_resource_cleanup("tmp-1", now(), now() + timedelta(minutes=5))
    failed = await store.mark_temp_cleanup_failed("tmp-1", failed_claim.cleanup_claim_token, "Cookie=UID=abc")
    assert failed.cleanup_status == "failed"
    assert failed.cleanup_attempt_count == 1
    assert "UID=abc" not in (failed.last_error or "")
    assert [item.resource_id for item in await store.list_due_temp_resources(now(), limit=10)] == ["tmp-1"]
    done_claim = await store.claim_temp_resource_cleanup("tmp-1", now(), now() + timedelta(minutes=5))
    done = await store.mark_temp_cleanup_done("tmp-1", done_claim.cleanup_claim_token)
    assert done.cleanup_status == "done"


async def test_list_due_temp_resources_treats_nonnumeric_limit_as_minimum(store):
    resource_a = TemporaryResourceRecord(
        "tmp-a",
        "openlist_storage",
        "quark_share",
        "/mnt/a",
        None,
        "quark:a",
        now() - timedelta(seconds=2),
        "pending",
    )
    resource_b = TemporaryResourceRecord(
        "tmp-b",
        "openlist_storage",
        "quark_share",
        "/mnt/b",
        None,
        "quark:b",
        now() - timedelta(seconds=1),
        "pending",
    )
    await store.upsert_temp_resource(resource_a)
    await store.upsert_temp_resource(resource_b)

    due = await store.list_due_temp_resources(now(), limit="abc")

    assert [item.resource_id for item in due] == ["tmp-a"]


async def test_expired_temp_resource_is_held_while_matching_task_awaits_confirmation(store):
    mount_path = "/夸克网盘/SubNotifyHub-Rapid-selection-task"
    stored = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "tmp-awaiting",
            "provider_saved_share",
            "quark_share",
            mount_path,
            "folder-fid",
            "quark-share:source",
            now() - timedelta(minutes=1),
            "pending",
        )
    )
    await store.create_task(
        replace(
            make_task("task-awaiting", status=TaskStatus.AWAITING_CONFIRMATION),
            source_type="openlist_path",
            provider="openlist",
            source_path=f"{mount_path}/movie.mkv",
            source_temp_resource_id=stored.resource_id,
            source_temp_resource_version=stored.lifecycle_version,
        )
    )

    assert await store.list_due_temp_resources(now(), limit=10) == ()

    await store.update_task("task-awaiting", TransferTaskPatch(status=TaskStatus.FAILED))
    assert [item.resource_id for item in await store.list_due_temp_resources(now(), limit=10)] == ["tmp-awaiting"]


async def test_reopened_persistent_store_loads_tasks_before_temp_cleanup(tmp_path):
    db_path = tmp_path / "runtime.db"
    mount_path = "/夸克网盘/SubNotifyHub-Rapid-selection-task"
    store = PersistentNetdiskRapidStore(db_path)
    stored = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "tmp-awaiting",
            "provider_saved_share",
            "quark_share",
            mount_path,
            "folder-fid",
            "quark-share:source",
            now() - timedelta(minutes=1),
            "pending",
        )
    )
    await store.create_task(
        replace(
            make_task("task-awaiting", status=TaskStatus.AWAITING_CONFIRMATION),
            source_type="openlist_path",
            provider="openlist",
            source_path=f"{mount_path}/movie.mkv",
            source_temp_resource_id=stored.resource_id,
            source_temp_resource_version=stored.lifecycle_version,
        )
    )

    reopened = PersistentNetdiskRapidStore(db_path)

    assert await reopened.list_due_temp_resources(now(), limit=10) == ()


async def test_persistent_store_reopens_existing_records(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task("persisted"))

    reopened = PersistentNetdiskRapidStore(db_path)
    assert (await reopened.get_task("persisted")).task_id == "persisted"


async def test_persistent_link_cache_does_not_write_signed_url_or_headers_plaintext(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)

    await store.save_link_record(LinkCacheRecord("source-1", "https://download.example/a?token=secret", {"Authorization": "Bearer x"}))

    with sqlite3.connect(db_path) as conn:
        payload = conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = 'link' AND key = 'source-1'").fetchone()[0]
    assert "https://download.example/a?token=secret" not in payload
    assert "token=secret" not in payload
    assert "Authorization" not in payload
    assert "Bearer x" not in payload


async def test_persistent_task_does_not_write_share_password_plaintext(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)

    await store.create_task(
        make_task("secret-task").__class__(
            **{
                **make_task("secret-task").__dict__,
                "source_password": "secret-pass",
                "source_password_required": True,
            }
        )
    )

    in_process = await store.get_task("secret-task")
    assert in_process.source_password == "secret-pass"
    with sqlite3.connect(db_path) as conn:
        payload = conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = 'task' AND key = 'secret-task'").fetchone()[0]
    assert "secret-pass" not in payload

    reopened = PersistentNetdiskRapidStore(db_path)
    restored = await reopened.get_task("secret-task")
    assert restored.source_password is None
    assert restored.source_password_required is True


async def test_persistent_list_tasks_keeps_in_process_share_password(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(
        make_task("secret-task").__class__(
            **{
                **make_task("secret-task").__dict__,
                "source_password": "secret-pass",
                "source_password_required": True,
            }
        )
    )

    page, cursor = await store.list_tasks(limit=10, cursor=None, status=None)

    assert cursor is None
    assert page[0].task_id == "secret-task"
    assert page[0].source_password == "secret-pass"
    assert page[0].source_password_required is True


async def test_persistent_temporary_mark_survives_store_reopen(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    expires_at = now() + timedelta(minutes=15)

    saved = await store.save_temporary_mark(TemporaryMark("rapid_temp_file", "guangya", "file-1", expires_at))
    assert isinstance(saved, TemporaryMark)

    reopened = PersistentNetdiskRapidStore(db_path)
    restored = await reopened.get_temporary_mark("rapid_temp_file", "guangya", "file-1")
    assert restored is not None
    assert restored.kind == "rapid_temp_file"
    assert restored.provider == "guangya"
    assert restored.file_id == "file-1"
    assert restored.expires_at == expires_at

    assert await reopened.get_temporary_mark("rapid_temp_file", "guangya", "missing") is None


async def test_persistent_temporary_marker_filters_expired_marks(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    now_at = now()

    await store.mark("rapid_temp_file", "guangya", "fresh", now_at + timedelta(minutes=15))
    await store.mark("rapid_temp_file", "guangya", "expired", now_at - timedelta(seconds=1))

    reopened = PersistentNetdiskRapidStore(db_path)
    assert await reopened.is_marked("rapid_temp_file", "guangya", "fresh", now=now_at) is True
    assert await reopened.is_marked("rapid_temp_file", "guangya", "expired", now=now_at) is False
    assert await reopened.get_temporary_mark("rapid_temp_file", "guangya", "expired") is None


async def test_persistent_store_enables_wal_and_busy_timeout(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_task(make_task())

    async with store._connection() as conn:
        journal_cursor = await conn.execute("PRAGMA journal_mode")
        journal_row = await journal_cursor.fetchone()
        busy_cursor = await conn.execute("PRAGMA busy_timeout")
        busy_row = await busy_cursor.fetchone()

    assert str(journal_row[0]).lower() == "wal"
    assert int(busy_row[0]) >= 5000


async def test_persistent_store_sets_busy_timeout_and_closes_wal_cursor_before_schema(tmp_path, monkeypatch):
    statements: list[str] = []

    class JournalCursor:
        async def close(self):
            statements.append("close WAL cursor")

    class FakeConnection:
        row_factory = None

        async def execute(self, sql: str, *_args, **_kwargs):
            statements.append(sql.strip())
            if sql == "PRAGMA journal_mode=WAL":
                return JournalCursor()

        async def commit(self):
            return None

        async def close(self):
            return None

        def is_alive(self) -> bool:
            return False

    async def _fake_connect(_path):
        return FakeConnection()

    monkeypatch.setattr("services.netdisk_rapid.persistent_store.aiosqlite.connect", _fake_connect)
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")

    async with store._connection():
        pass
    async with store._connection():
        pass

    assert statements[:3] == ["PRAGMA busy_timeout=5000", "PRAGMA journal_mode=WAL", "close WAL cursor"]
    assert statements.count("PRAGMA journal_mode=WAL") == 1


async def test_concurrent_update_task_does_not_lose_updates(tmp_path):
    # run_no 是经典 read-modify-write 累积：N 个并发 increment_run_no 更新，无锁时协程各读旧基线、
    # 后写的 _put 覆盖前写结果 → 最终 run_no < N（丢更新）。加锁串行化后应恰好等于 N。
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    created = await store.create_task(make_task("task-1"))

    bumps = 12
    await asyncio.gather(*(store.update_task("task-1", TransferTaskPatch(increment_run_no=True)) for _ in range(bumps)))

    reopened = await PersistentNetdiskRapidStore(db_path).get_task("task-1")
    assert reopened.run_no == created.run_no + bumps


async def test_concurrent_append_attempt_keeps_all_attempts(tmp_path):
    # 并发 append_attempt：无锁 RMW 下 attempt 可能互相覆盖或漏写，断言全部保留。
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    await store.create_task(make_task("task-1"))

    def _attempt(run_no: int) -> TransferAttemptRecord:
        return TransferAttemptRecord(TransferMode.REJECT, "ERR", "boom", phase="retry", run_no=run_no)

    await asyncio.gather(*(store.append_attempt("task-1", _attempt(run_no)) for run_no in range(8)))

    attempts = await PersistentNetdiskRapidStore(db_path).list_attempts("task-1")
    assert sorted(item.run_no for item in attempts) == list(range(8))


async def test_probe_failure_accessors_available_on_persistent_and_async_stores(tmp_path):
    # 回归：usecase 在原生探测失败时同步调用 store.save_probe_failure；
    # 生产用 PersistentNetdiskRapidStore（继承 async 基类），历史上缺该方法导致
    # NETDISK_RAPID_TASK_FAILED('...has no attribute save_probe_failure')。
    for store in (AsyncInMemoryNetdiskRapidStore(), PersistentNetdiskRapidStore(tmp_path / "runtime.db")):
        assert store.get_probe_failure("quark_share", "qid") is None
        store.save_probe_failure("quark_share", "qid", "NATIVE_PROBE_UNIMPLEMENTED")
        assert store.get_probe_failure("quark_share", "qid") == "NATIVE_PROBE_UNIMPLEMENTED"


async def test_temp_cleanup_claim_blocks_owner_acquire_and_recovers_after_reopen(tmp_path):
    db_path = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(db_path)
    claimed_at = now()
    resource = TemporaryResourceRecord(
        "tmp-cleanup-claim",
        "openlist_storage",
        "quark_share",
        "/mount/claim",
        "folder-fid",
        "quark_share:claim",
        claimed_at - timedelta(seconds=1),
        "pending",
    )
    await store.upsert_temp_resource(resource)

    claimed = await store.claim_temp_resource_cleanup(
        resource.resource_id,
        claimed_at,
        claimed_at + timedelta(minutes=5),
    )

    assert claimed is not None and claimed.cleanup_status == "cleaning"
    with pytest.raises(NetdiskRapidError) as exc:
        await PersistentNetdiskRapidStore(db_path).acquire_temp_resource(
            resource.resource_id,
            "task-new",
            claimed_at + timedelta(hours=1),
            claimed.lifecycle_version,
        )
    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"

    reopened = PersistentNetdiskRapidStore(db_path)
    assert await reopened.list_due_temp_resources(claimed_at + timedelta(minutes=4), limit=10) == ()
    due = await reopened.list_due_temp_resources(claimed_at + timedelta(minutes=6), limit=10)
    assert [item.resource_id for item in due] == [resource.resource_id]
