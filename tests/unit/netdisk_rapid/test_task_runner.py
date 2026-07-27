from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskRecord,
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def make_task(task_id: str = "task-1", *, source_type: str = "openlist_path", source_path: str = "/a.mkv", batch_id: str | None = None) -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id=task_id,
        source_type=source_type,  # type: ignore[arg-type]
        provider="openlist",
        source_identity=f"source:{task_id}",
        source_path=source_path,
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        batch_id=batch_id,
    )


class FakeIngestExecutor:
    def __init__(self, result: TransferUsecaseResult | None = None) -> None:
        self.calls = []
        self.result = result or TransferUsecaseResult(
            True,
            TransferMode.TARGET_HASH_RAPID,
            (
                TransferAttemptRecord(
                    TransferMode.TARGET_HASH_RAPID,
                    material_mode=MaterialMode.STRICT_RAPID,
                    source_stage=SourceStage.OPENLIST,
                    phase="target_rapid_init",
                ),
            ),
        )
        self.released = []

    async def execute(self, record, *, progress_sink, cancel_requested):
        self.calls.append((record, progress_sink, cancel_requested))
        return self.result

    async def release_task(self, record):
        self.released.append(record.task_id)


class UnexpectedFailureExecutor(FakeIngestExecutor):
    async def execute(self, record, *, progress_sink, cancel_requested):
        raise Exception("unexpected failure with token=secret")


class ProgressExecutor(FakeIngestExecutor):
    async def execute(self, record, *, progress_sink, cancel_requested):
        assert progress_sink is not None
        await progress_sink(TaskStatus.HASHING, 3, 6)
        await progress_sink(TaskStatus.HASHING, 6, 6)
        await progress_sink(TaskStatus.RAPIDING, 0, 6)
        return await super().execute(record, progress_sink=progress_sink, cancel_requested=cancel_requested)


class ClampedProgressExecutor(FakeIngestExecutor):
    async def execute(self, record, *, progress_sink, cancel_requested):
        assert progress_sink is not None
        await progress_sink(TaskStatus.HASHING, -3, 6)
        await progress_sink(TaskStatus.HASHING, 4, 6)
        await progress_sink(TaskStatus.HASHING, 2, 6)
        await progress_sink(TaskStatus.HASHING, 10, 6)
        await progress_sink(TaskStatus.HASHING, 10, 6)
        return await super().execute(record, progress_sink=progress_sink, cancel_requested=cancel_requested)


class MutableCancelContext:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel_requested(self) -> bool:
        return self.cancelled


class CancelDuringProgressExecutor(FakeIngestExecutor):
    def __init__(self, store: AsyncInMemoryNetdiskRapidStore, context: MutableCancelContext) -> None:
        super().__init__()
        self.store = store
        self.context = context

    async def execute(self, record, *, progress_sink, cancel_requested):
        assert progress_sink is not None
        await progress_sink(TaskStatus.HASHING, 3, 6)
        await self.store.update_task("task-1", TransferTaskPatch(status=TaskStatus.CANCEL_REQUESTED))
        self.context.cancelled = True
        await progress_sink(TaskStatus.UPLOADING, 4, 6)
        return await super().execute(record, progress_sink=progress_sink, cancel_requested=cancel_requested)


class RecordingStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self) -> None:
        super().__init__()
        self.patches = []

    async def update_task(self, task_id, patch):
        self.patches.append(patch)
        return await super().update_task(task_id, patch)


class UnifiedIngestExecutor:
    def __init__(self, result: TransferUsecaseResult | None = None) -> None:
        self.result = result or TransferUsecaseResult(True, TransferMode.OPENLIST_COPY)
        self.calls = []

    async def execute(self, record, *, progress_sink, cancel_requested):
        self.calls.append((record, progress_sink, cancel_requested))
        return self.result


@pytest.mark.parametrize(
    ("source_type", "source_path"),
    [
        ("share_url", "https://pan.quark.cn/s/qid"),
        ("openlist_path", "/a.mkv"),
        ("openlist_share", "/share/a.mkv"),
        ("dynamic_share", "/dynamic/a.mkv"),
    ],
)
async def test_runner_routes_every_source_type_through_one_ingest_execute(
    source_type: str,
    source_path: str,
) -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task(source_type=source_type, source_path=source_path))
    ingest = UnifiedIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    assert len(ingest.calls) == 1
    assert ingest.calls[0][0].source_type == source_type
    assert (await store.get_task("task-1")).status is TaskStatus.SUCCESS


async def test_runner_does_not_reject_unconfigured_rapid_target_before_ingest_fallback() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = UnifiedIngestExecutor(TransferUsecaseResult(True, TransferMode.OPENLIST_COPY))
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    saved = await store.get_task("task-1")
    assert len(ingest.calls) == 1
    assert saved.status is TaskStatus.SUCCESS
    assert saved.transfer_mode is TransferMode.OPENLIST_COPY


async def test_runner_executes_openlist_path_and_updates_existing_task() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.SUCCESS
    assert task.transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert task.material_mode is MaterialMode.STRICT_RAPID
    assert task.source_stage is SourceStage.OPENLIST
    assert [call[0].source_path for call in ingest.calls] == ["/a.mkv"]
    assert [attempt.phase for attempt in await store.list_attempts("task-1")] == ["target_rapid_init"]


async def test_runner_persists_usecase_stage_and_byte_progress() -> None:
    store = RecordingStore()
    await store.create_task(make_task())
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ProgressExecutor())

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    progress_patches = [
        (patch.status, patch.progress_bytes, patch.total_bytes) for patch in store.patches if patch.status in {TaskStatus.HASHING, TaskStatus.RAPIDING}
    ]
    assert progress_patches == [
        (TaskStatus.HASHING, 3, 6),
        (TaskStatus.HASHING, 6, 6),
        (TaskStatus.RAPIDING, 0, 6),
    ]
    assert (await store.get_task("task-1")).status is TaskStatus.SUCCESS


async def test_runner_clamps_progress_keeps_it_monotonic_and_skips_duplicate_updates() -> None:
    store = RecordingStore()
    await store.create_task(make_task())
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ClampedProgressExecutor())

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    progress_patches = [(patch.progress_bytes, patch.total_bytes) for patch in store.patches if patch.status is TaskStatus.HASHING]
    assert progress_patches == [(0, 6), (4, 6), (6, 6)]


async def test_runner_does_not_overwrite_cancel_requested_with_late_progress() -> None:
    store = RecordingStore()
    await store.create_task(make_task())
    context = MutableCancelContext()
    runner = NetdiskRapidTaskRunner(
        store=store,
        ingest_executor=CancelDuringProgressExecutor(store, context),
    )

    await runner.run_task("task-1", context)

    assert not any(patch.status is TaskStatus.UPLOADING for patch in store.patches)
    assert (await store.get_task("task-1")).status is TaskStatus.CANCELLED


async def test_runner_does_not_cancel_for_string_false_context() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: "false"))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.SUCCESS
    assert [call[0].source_path for call in ingest.calls] == ["/a.mkv"]
    assert [attempt.phase for attempt in await store.list_attempts("task-1")] == ["target_rapid_init"]


async def test_runner_passes_complete_share_record_to_ingest_executor() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(
        make_task(source_type="share_url", source_path="https://115.com/s/swn123").__class__(
            **{
                **make_task(source_type="share_url", source_path="https://115.com/s/swn123").__dict__,
                "source_password": "pw",
                "source_password_required": True,
            }
        )
    )
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    record = ingest.calls[0][0]
    assert record.source_password == "pw"


async def test_runner_passes_openlist_share_identity_path_and_password_to_ingest() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    await store.create_task(
        TransferTaskRecord(
            task_id="share-task",
            source_type="openlist_share",
            provider="openlist",
            source_identity="openlist:share:hash",
            source_path="/movie/a.mkv",
            target_type="115_normal",
            target_cid="0",
            transfer_mode=TransferMode.REJECT,
            material_mode=MaterialMode.REJECT,
            source_stage=SourceStage.NONE,
            status=TaskStatus.PENDING,
            created_at=now,
            updated_at=now,
            source_share_id="share-id",
            source_password="pw",
            source_password_required=True,
        )
    )
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("share-task", SimpleNamespace(cancel_requested=lambda: False))

    record = ingest.calls[0][0]
    assert record.source_type == "openlist_share"
    assert record.source_share_id == "share-id"
    assert record.source_path == "/movie/a.mkv"
    assert record.source_password == "pw"


async def test_runner_persists_target_failure_returned_by_ingest() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = FakeIngestExecutor(
        TransferUsecaseResult(
            False,
            TransferMode.OPENLIST_COPY,
            error_code="OPENLIST_TRANSFER_TARGET_NOT_CONFIGURED",
            error_message="OpenList 115 target is not configured",
        )
    )
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.FAILED
    assert task.error_code == "OPENLIST_TRANSFER_TARGET_NOT_CONFIGURED"
    assert len(ingest.calls) == 1


async def test_runner_persists_openlist_move_result_from_ingest() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    task = make_task().__class__(
        **{
            **make_task().__dict__,
            "provider": "quark_share",
            "owned_temp_resource_id": "quark-saved:selection-1",
        }
    )
    await store.create_task(task)
    ingest = FakeIngestExecutor(
        TransferUsecaseResult(
            True,
            TransferMode.OPENLIST_MOVE,
            (
                TransferAttemptRecord(
                    TransferMode.OPENLIST_MOVE,
                    material_mode=MaterialMode.REJECT,
                    source_stage=SourceStage.OPENLIST,
                    phase="openlist_transfer",
                ),
            ),
        )
    )
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task(task.task_id, SimpleNamespace(cancel_requested=lambda: False))

    saved = await store.get_task(task.task_id)
    assert saved.status is TaskStatus.SUCCESS
    assert saved.transfer_mode is TransferMode.OPENLIST_MOVE
    assert [call[0].task_id for call in ingest.calls] == [task.task_id]


async def test_runner_leaves_share_provider_resolution_to_ingest() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    task = make_task(source_type="share_url", source_path="https://pan.quark.cn/s/qid")
    task = task.__class__(**{**task.__dict__, "provider": "unknown"})
    await store.create_task(task)
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task(task.task_id, SimpleNamespace(cancel_requested=lambda: False))

    saved = await store.get_task(task.task_id)
    assert saved.status is TaskStatus.SUCCESS
    assert ingest.calls[0][0].provider == "unknown"
    assert saved.provider == "unknown"


async def test_runner_marks_task_failed_when_ingest_raises_unexpected_exception() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = UnexpectedFailureExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.FAILED
    assert task.error_code == "NETDISK_RAPID_TASK_FAILED"
    assert "secret" not in (task.error_message or "")
    assert [attempt.error_code for attempt in await store.list_attempts("task-1")] == ["NETDISK_RAPID_TASK_FAILED"]
    assert ingest.released == ["task-1"]


async def test_runner_skips_terminal_cancelled_task_without_execute() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    task = make_task()
    await store.create_task(task.__class__(**{**task.__dict__, "status": TaskStatus.CANCELLED}))
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.CANCELLED
    assert ingest.calls == []
    assert await store.list_attempts("task-1") == ()


class CancelAfterSuccessContext:
    """cancel_requested is False before execute, True after — models a task that
    physically succeeded on 115 just as the user requested cancellation."""

    def __init__(self) -> None:
        self._calls = 0

    def cancel_requested(self) -> bool:
        self._calls += 1
        return self._calls > 1


async def test_runner_cancel_after_success_keeps_cancelled_but_records_transfer_mode() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=FakeIngestExecutor())

    await runner.run_task("task-1", CancelAfterSuccessContext())

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.CANCELLED

    # The cancel attempt must stay observable: it preserves the real transfer mode
    # that actually succeeded plus a marker, instead of a bare REJECT that hides it.
    attempts = await store.list_attempts("task-1")
    cancel_attempts = [a for a in attempts if a.phase == "cancel"]
    assert len(cancel_attempts) == 1
    cancel = cancel_attempts[0]
    assert cancel.transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert cancel.reason == "cancelled_after_success"


async def test_runner_cancel_before_execute_records_plain_reject() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(make_task())
    ingest = FakeIngestExecutor()
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ingest)

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: True))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.CANCELLED
    # Cancelled before any execute: no result to preserve, stays a plain REJECT with no success marker.
    assert ingest.calls == []
    cancel_attempts = [a for a in await store.list_attempts("task-1") if a.phase == "cancel"]
    assert len(cancel_attempts) == 1
    assert cancel_attempts[0].transfer_mode is TransferMode.REJECT
    assert cancel_attempts[0].reason is None
    assert ingest.released == ["task-1"]


async def test_runner_updates_batch_child_item_and_batch_aggregate() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    await store.create_batch(
        BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, "115_normal", "0", "/movies", now, now, total_count=1)
    )
    task = make_task(batch_id="batch-1")
    await store.create_task(task)
    await store.upsert_batch_item(
        BatchItemRecord("batch-1", task.source_identity, "115_normal", "0", task.source_path, TaskStatus.PENDING, now, now, task_id=task.task_id, size=10)
    )
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=FakeIngestExecutor())

    await runner.run_task(task.task_id, SimpleNamespace(cancel_requested=lambda: False))

    items = await store.list_batch_items("batch-1")
    assert items[0].status is TaskStatus.SUCCESS
    batch = await store.get_batch("batch-1")
    assert batch.status is BatchStatus.SUCCESS
    assert batch.success_count == 1


async def test_runner_keeps_batch_running_while_child_is_moving() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    await store.create_batch(
        BatchTaskRecord("batch-1", BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, "115_normal", "0", "/movies", now, now, total_count=1)
    )
    task = make_task(batch_id="batch-1")
    await store.create_task(task)
    await store.upsert_batch_item(
        BatchItemRecord("batch-1", task.source_identity, "115_normal", "0", task.source_path, TaskStatus.MOVING, now, now, task_id=task.task_id, size=10)
    )
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=FakeIngestExecutor())

    await runner._recompute_batch_status("batch-1")

    assert (await store.get_batch("batch-1")).status is BatchStatus.RUNNING


class _TerminalCommitFailingStore(AsyncInMemoryNetdiskRapidStore):
    """建模持久化瞬时故障：提交成功终态失败，但仍能落库失败终态。"""

    async def update_task(self, task_id, patch):
        if patch.status is TaskStatus.SUCCESS:
            raise RuntimeError("transient store failure while committing success")
        return await super().update_task(task_id, patch)


async def test_runner_moves_task_to_terminal_state_when_post_execute_commit_fails() -> None:
    store = _TerminalCommitFailingStore()
    await store.create_task(make_task())
    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=FakeIngestExecutor())

    await runner.run_task("task-1", SimpleNamespace(cancel_requested=lambda: False))

    task = await store.get_task("task-1")
    assert task.status is TaskStatus.FAILED
    assert task.error_code == "NETDISK_RAPID_TASK_FAILED"


async def test_runner_preserves_provider_update_made_inside_ingest() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    task = make_task(source_type="share_url", source_path="https://pan.quark.cn/s/qid")
    task = task.__class__(**{**task.__dict__, "provider": "unknown"})
    await store.create_task(task)

    class ProviderResolvingIngest(FakeIngestExecutor):
        async def execute(self, record, *, progress_sink, cancel_requested):
            await store.update_task(record.task_id, TransferTaskPatch(provider="quark_share"))
            return await super().execute(
                record,
                progress_sink=progress_sink,
                cancel_requested=cancel_requested,
            )

    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=ProviderResolvingIngest())

    await runner.run_task(task.task_id, SimpleNamespace(cancel_requested=lambda: False))

    assert (await store.get_task(task.task_id)).provider == "quark_share"
