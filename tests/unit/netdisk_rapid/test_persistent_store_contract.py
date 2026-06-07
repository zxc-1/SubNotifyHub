from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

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
    await store.upsert_temp_resource(resource)
    owner = await store.acquire_temp_resource("tmp-1", "task-1", now() + timedelta(minutes=5))
    assert isinstance(owner, TempResourceOwnerRecord)
    assert await store.list_due_temp_resources(now(), limit=10) == ()

    await store.release_temp_resource_owner("tmp-1", "task-1")
    assert [item.resource_id for item in await store.list_due_temp_resources(now(), limit=10)] == ["tmp-1"]
    failed = await store.mark_temp_cleanup_failed("tmp-1", "Cookie=UID=abc")
    assert failed.cleanup_status == "failed"
    assert failed.cleanup_attempt_count == 1
    assert "UID=abc" not in (failed.last_error or "")
    done = await store.mark_temp_cleanup_done("tmp-1")
    assert done.cleanup_status == "done"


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
