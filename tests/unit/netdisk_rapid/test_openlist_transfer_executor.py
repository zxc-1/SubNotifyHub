from __future__ import annotations

import importlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    MaterialMode,
    OpenListTransferOperation,
    SourceCapability,
    SourceDisposition,
    SourceObject,
    SourceStage,
    TaskStatus,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def executor_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_transfer_executor")
    except ModuleNotFoundError:
        pytest.fail("OpenList transfer executor module is not implemented")


def client_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_transfer_client")
    except ModuleNotFoundError:
        pytest.fail("OpenList transfer client module is not implemented")


def source(path: str = "/share/Movie.mkv") -> SourceObject:
    return SourceObject(
        provider="openlist",
        identity=f"openlist:{path}",
        path=path,
        name="Movie.mkv",
        size=100,
        is_dir=False,
        capability=SourceCapability(can_read_range=True),
    )


def resolved(disposition: SourceDisposition, *, path: str = "/share/Movie.mkv"):
    return SimpleNamespace(source=source(path), disposition=disposition)


def record(
    *,
    operation: OpenListTransferOperation | None = None,
    task_id: str | None = None,
    retry_requested: bool = False,
    source_path: str = "/share/Movie.mkv",
) -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task-1",
        source_type="openlist_path",
        provider="openlist",
        source_identity="source-1",
        source_path=source_path,
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_disposition=(SourceDisposition.OWNED_TEMPORARY if operation is OpenListTransferOperation.MOVE else SourceDisposition.PERSISTENT_PATH),
        openlist_transfer_operation=operation,
        openlist_transfer_task_id=task_id,
        openlist_transfer_source_path=source_path if task_id else None,
        openlist_transfer_target_path="/115网盘" if task_id else None,
        openlist_transfer_retry_requested=retry_requested,
    )


def task(state: str, *, task_id: str, progress: float = 100, error: str | None = None):
    return client_module().OpenListTransferTask(task_id, state, state, progress, 100, error)


class FakeClient:
    def __init__(self, *, submitted=None, states=None) -> None:
        self.submitted = submitted
        self.states = list(states or [])
        self.submit_calls = []
        self.info_calls = []
        self.cancel_calls = []
        self.retry_calls = []

    async def submit(self, operation, source_path, destination):
        self.submit_calls.append((operation, source_path, destination))
        return client_module().OpenListTransferSubmission(self.submitted)

    async def info(self, operation, task_id):
        self.info_calls.append((operation, task_id))
        return self.states.pop(0)

    async def cancel(self, operation, task_id):
        self.cancel_calls.append((operation, task_id))

    async def retry(self, operation, task_id):
        self.retry_calls.append((operation, task_id))


class FakeTargetResolver:
    def __init__(self) -> None:
        self.calls = []

    async def resolve(self, target_cid):
        self.calls.append(target_cid)
        return "/115网盘"


class FakeOpenListApi:
    def __init__(self, existing: set[str]) -> None:
        self.existing = set(existing)
        self.calls = []

    async def get_path_item(self, path):
        self.calls.append(path)
        if path not in self.existing:
            raise NetdiskRapidError("OPENLIST_API_FAILED", "not found")
        return {"path": path, "name": path.rsplit("/", 1)[-1], "is_dir": False}


async def build(record_value, client, api):
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(record_value)
    subject = executor_module().OpenListTransferExecutor(
        store=store,
        openlist_api=api,
        target_resolver=FakeTargetResolver(),
        transfer_client=client,
        poll_interval=0,
    )
    return subject, store


async def test_operation_is_selected_only_from_source_disposition() -> None:
    operation_for = executor_module().OpenListTransferExecutor.operation_for

    assert operation_for(SourceDisposition.OWNED_TEMPORARY) is OpenListTransferOperation.MOVE
    assert operation_for(SourceDisposition.TEMPORARY_READONLY_MOUNT) is OpenListTransferOperation.COPY
    assert operation_for(SourceDisposition.PERSISTENT_PATH) is OpenListTransferOperation.COPY


@pytest.mark.parametrize(
    ("disposition", "operation", "source_path", "expected_calls"),
    [
        (
            SourceDisposition.PERSISTENT_PATH,
            OpenListTransferOperation.COPY,
            "/share/Movie.mkv",
            ["/115网盘/Movie.mkv"],
        ),
        (
            SourceDisposition.OWNED_TEMPORARY,
            OpenListTransferOperation.MOVE,
            "/quark-tmp/Movie.mkv",
            ["/115网盘/Movie.mkv", "/quark-tmp/Movie.mkv"],
        ),
    ],
)
async def test_success_verification_distinguishes_copy_from_move(disposition, operation, source_path, expected_calls) -> None:
    remote = task("succeeded", task_id=f"{operation.value}-1")
    client = FakeClient(submitted=remote)
    api = FakeOpenListApi({"/115网盘/Movie.mkv"})
    rec = record(source_path=source_path)
    subject, store = await build(rec, client, api)

    result = await subject.execute(
        rec,
        resolved(disposition, path=source_path),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert result.transfer_mode is (TransferMode.OPENLIST_COPY if operation is OpenListTransferOperation.COPY else TransferMode.OPENLIST_MOVE)
    assert len(result.attempts) == 1
    assert result.attempts[0].phase == "openlist_transfer"
    assert result.attempts[0].source_stage is SourceStage.OPENLIST
    assert result.attempts[0].transfer_mode is result.transfer_mode
    assert client.submit_calls == [(operation, source_path, "/115网盘")]
    assert api.calls == expected_calls
    saved = await store.get_task(rec.task_id)
    assert saved.openlist_transfer_operation is operation
    assert saved.openlist_transfer_task_id == f"{operation.value}-1"


async def test_persisted_copy_task_resumes_without_second_submit() -> None:
    rec = record(operation=OpenListTransferOperation.COPY, task_id="copy-1")
    client = FakeClient(states=[task("succeeded", task_id="copy-1")])
    subject, _store = await build(rec, client, FakeOpenListApi({"/115网盘/Movie.mkv"}))

    result = await subject.execute(
        rec,
        resolved(SourceDisposition.PERSISTENT_PATH),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert client.submit_calls == []
    assert client.info_calls == [(OpenListTransferOperation.COPY, "copy-1")]


async def test_explicit_retry_preserves_copy_operation_and_remote_task_id() -> None:
    rec = record(operation=OpenListTransferOperation.COPY, task_id="copy-1", retry_requested=True)
    client = FakeClient(
        states=[
            task("failed", task_id="copy-1", progress=20),
            task("running", task_id="copy-1", progress=50),
            task("succeeded", task_id="copy-1"),
        ]
    )
    subject, store = await build(rec, client, FakeOpenListApi({"/115网盘/Movie.mkv"}))

    result = await subject.execute(
        rec,
        resolved(SourceDisposition.PERSISTENT_PATH),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert client.retry_calls == [(OpenListTransferOperation.COPY, "copy-1")]
    assert client.submit_calls == []
    assert (await store.get_task(rec.task_id)).openlist_transfer_retry_requested is False


async def test_cancel_preserves_move_operation_until_remote_terminal() -> None:
    rec = record(source_path="/quark-tmp/Movie.mkv")
    client = FakeClient(
        submitted=task("running", task_id="move-1", progress=10),
        states=[task("cancelled", task_id="move-1", progress=10)],
    )
    subject, _store = await build(rec, client, FakeOpenListApi(set()))

    result = await subject.execute(
        rec,
        resolved(SourceDisposition.OWNED_TEMPORARY, path="/quark-tmp/Movie.mkv"),
        progress_sink=None,
        cancel_requested=lambda: True,
    )

    assert result.success is False
    assert result.transfer_mode is TransferMode.OPENLIST_MOVE
    assert result.error_code == "OPENLIST_TRANSFER_CANCELLED"
    assert len(result.attempts) == 1
    assert result.attempts[0].phase == "openlist_transfer"
    assert result.attempts[0].error_code == "OPENLIST_TRANSFER_CANCELLED"
    assert result.attempts[0].source_stage is SourceStage.OPENLIST
    assert client.cancel_calls == [(OpenListTransferOperation.MOVE, "move-1")]
