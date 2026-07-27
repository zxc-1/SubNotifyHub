from __future__ import annotations

from datetime import UTC, datetime

import pytest

from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.ingest_executor import OpenListIngestExecutor
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceDisposition,
    SourceObject,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.openlist_source_resolver import ResolvedOpenListSource

pytestmark = pytest.mark.asyncio


def task(**changes) -> TransferTaskRecord:
    now = datetime.now(UTC)
    values = {
        "task_id": "task-1",
        "source_type": "openlist_path",
        "provider": "openlist",
        "source_identity": "openlist:/source/Movie.mkv",
        "source_path": "/source/Movie.mkv",
        "target_type": "115_normal",
        "target_cid": "0",
        "transfer_mode": TransferMode.REJECT,
        "material_mode": MaterialMode.REJECT,
        "source_stage": SourceStage.NONE,
        "status": TaskStatus.PENDING,
        "created_at": now,
        "updated_at": now,
    }
    values.update(changes)
    return TransferTaskRecord(**values)


def resolved() -> ResolvedOpenListSource:
    return ResolvedOpenListSource(
        SourceObject(
            provider="openlist",
            identity="openlist:/source/Movie.mkv",
            path="/source/Movie.mkv",
            name="Movie.mkv",
            size=6,
            is_dir=False,
        ),
        None,
        SourceDisposition.PERSISTENT_PATH,
    )


def attempt(mode: TransferMode, phase: str, error_code: str | None = None) -> TransferAttemptRecord:
    return TransferAttemptRecord(
        mode,
        error_code=error_code,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.OPENLIST,
        phase=phase,
    )


class Resolver:
    def __init__(self, value, events):
        self.value = value
        self.events = events

    async def resolve(self, record):
        self.events.append("resolve")
        return self.value

    def provider_for(self, record):
        return record.provider


class Rapid:
    def __init__(self, result, events):
        self.result = result
        self.events = events
        self.calls = []

    async def attempt(self, source, *, target_cid, target_type, progress_sink):
        self.events.append("rapid")
        self.calls.append((source, target_cid, target_type, progress_sink))
        return self.result


class Transfer:
    def __init__(self, result, events):
        self.result = result
        self.events = events
        self.calls = []

    async def execute(self, record, source, *, progress_sink, cancel_requested):
        self.events.append("transfer")
        self.calls.append((record, source, progress_sink, cancel_requested))
        return self.result


class Cleaner:
    def __init__(self, events):
        self.events = events
        self.calls = []
        self.resource_calls = []

    async def cleanup(self, source, task_id):
        self.events.append("cleanup")
        self.calls.append((source, task_id))

    async def release(self, source, task_id):
        self.events.append("release")
        self.calls.append((source, task_id))

    async def release_resource(self, resource_id, task_id, lifecycle_version):
        self.resource_calls.append((resource_id, task_id, lifecycle_version))


def executor(rapid_result, transfer_result):
    events = []
    source = resolved()
    rapid = Rapid(rapid_result, events)
    transfer = Transfer(transfer_result, events)
    cleaner = Cleaner(events)
    ingest = OpenListIngestExecutor(
        source_resolver=Resolver(source, events),
        rapid_executor=rapid,
        transfer_executor=transfer,
        cleaner=cleaner,
    )
    return ingest, rapid, transfer, cleaner, events


async def test_rapid_success_cleans_source_without_openlist_transfer() -> None:
    rapid_attempt = attempt(TransferMode.TARGET_HASH_RAPID, "target_rapid_init")
    ingest, _rapid, transfer, cleaner, events = executor(
        TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID, (rapid_attempt,)),
        TransferUsecaseResult(True, TransferMode.OPENLIST_COPY),
    )

    result = await ingest.execute(task(), progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert result.attempts == (rapid_attempt,)
    assert transfer.calls == []
    assert len(cleaner.calls) == 1
    assert events == ["resolve", "rapid", "cleanup"]


async def test_rapid_failure_falls_back_to_transfer_and_merges_attempts() -> None:
    rapid_attempt = attempt(TransferMode.REJECT, "source_metadata_bridge", "SOURCE_HASH_UNAVAILABLE")
    transfer_attempt = attempt(TransferMode.OPENLIST_COPY, "openlist_transfer")
    ingest, _rapid, transfer, cleaner, events = executor(
        TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            (rapid_attempt,),
            "SOURCE_HASH_UNAVAILABLE",
            "source hash unavailable",
        ),
        TransferUsecaseResult(True, TransferMode.OPENLIST_COPY, (transfer_attempt,)),
    )

    result = await ingest.execute(task(), progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert result.transfer_mode is TransferMode.OPENLIST_COPY
    assert result.attempts == (rapid_attempt, transfer_attempt)
    assert len(transfer.calls) == 1
    assert len(cleaner.calls) == 1
    assert events == ["resolve", "rapid", "transfer", "cleanup"]


async def test_persisted_remote_transfer_skips_rapid_and_resumes_transfer() -> None:
    transfer_attempt = attempt(TransferMode.OPENLIST_MOVE, "openlist_transfer")
    ingest, rapid, transfer, cleaner, events = executor(
        TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID),
        TransferUsecaseResult(True, TransferMode.OPENLIST_MOVE, (transfer_attempt,)),
    )
    record = task(
        openlist_transfer_task_id="move-1",
        openlist_transfer_source_path="/source/Movie.mkv",
        openlist_transfer_target_path="/115",
    )

    result = await ingest.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert result.attempts == (transfer_attempt,)
    assert rapid.calls == []
    assert len(transfer.calls) == 1
    assert len(cleaner.calls) == 1
    assert events == ["resolve", "transfer", "cleanup"]


async def test_transfer_failure_wins_over_earlier_rapid_error_and_releases_source() -> None:
    rapid_attempt = attempt(TransferMode.REJECT, "target_rapid_init", "TARGET_AUTH_FAILED")
    transfer_attempt = attempt(TransferMode.OPENLIST_COPY, "openlist_transfer", "OPENLIST_TRANSFER_TASK_FAILED")
    ingest, _rapid, _transfer, cleaner, events = executor(
        TransferUsecaseResult(False, TransferMode.REJECT, (rapid_attempt,), "TARGET_AUTH_FAILED", "auth failed"),
        TransferUsecaseResult(
            False,
            TransferMode.OPENLIST_COPY,
            (transfer_attempt,),
            "OPENLIST_TRANSFER_TASK_FAILED",
            "copy failed",
        ),
    )

    result = await ingest.execute(task(), progress_sink=None, cancel_requested=lambda: False)

    assert result.success is False
    assert result.transfer_mode is TransferMode.OPENLIST_COPY
    assert result.error_code == "OPENLIST_TRANSFER_TASK_FAILED"
    assert result.error_message == "copy failed"
    assert result.attempts == (rapid_attempt, transfer_attempt)
    assert len(cleaner.calls) == 1
    assert events == ["resolve", "rapid", "transfer", "release"]


async def test_cancel_after_rapid_failure_releases_source_without_transfer() -> None:
    rapid_attempt = attempt(TransferMode.REJECT, "target_rapid_init", "TARGET_AUTH_FAILED")
    ingest, _rapid, transfer, cleaner, events = executor(
        TransferUsecaseResult(False, TransferMode.REJECT, (rapid_attempt,), "TARGET_AUTH_FAILED", "auth failed"),
        TransferUsecaseResult(True, TransferMode.OPENLIST_COPY),
    )

    result = await ingest.execute(task(), progress_sink=None, cancel_requested=lambda: True)

    assert result.success is False
    assert transfer.calls == []
    assert len(cleaner.calls) == 1
    assert events == ["resolve", "rapid", "release"]


async def test_release_task_uses_only_persisted_resource_identity_and_task_owner() -> None:
    ingest, _rapid, _transfer, cleaner, _events = executor(
        TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID),
        TransferUsecaseResult(True, TransferMode.OPENLIST_COPY),
    )

    await ingest.release_task(task(source_temp_resource_id="resource-1", source_path="/unrelated/path"))

    assert cleaner.resource_calls == [("resource-1", "task-1", 0)]


async def test_cleanup_exception_does_not_rewrite_proven_delivery_success() -> None:
    events = []

    class RaisingCleaner:
        async def cleanup(self, source, task_id):
            events.append("cleanup")
            raise RuntimeError("cleanup failed")

    source = resolved()
    ingest = OpenListIngestExecutor(
        source_resolver=Resolver(source, events),
        rapid_executor=Rapid(
            TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID),
            events,
        ),
        transfer_executor=Transfer(
            TransferUsecaseResult(True, TransferMode.OPENLIST_COPY),
            events,
        ),
        cleaner=RaisingCleaner(),
    )

    result = await ingest.execute(task(), progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert result.transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert events == ["resolve", "rapid", "cleanup"]
