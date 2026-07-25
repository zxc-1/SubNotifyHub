from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    DetectedShare,
    MaterialMode,
    OpenListInput,
    OpenListMovePreview,
    SourceCapability,
    SourceObject,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResult
from services.netdisk_rapid.openlist_move_client import OpenListMoveSubmission, OpenListMoveTask
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def executor_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_move_executor")
    except ModuleNotFoundError:
        pytest.fail("OpenList move executor module is not implemented")


def make_record(
    *,
    owned_resource_id: str | None = None,
    confirmed: bool = False,
    move_task_id: str | None = None,
    source_path: str | None = None,
    run_no: int = 1,
    retry_requested: bool = False,
) -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task-1",
        source_type="openlist_path" if owned_resource_id else "share_url",
        provider="openlist" if owned_resource_id else "quark_share",
        source_identity="source-1",
        source_path=source_path or ("/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv" if owned_resource_id else "https://pan.quark.cn/s/share"),
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        run_no=run_no,
        owned_temp_resource_id=owned_resource_id,
        openlist_move_confirmed=confirmed,
        openlist_move_task_id=move_task_id,
        openlist_move_source_path=source_path if move_task_id else None,
        openlist_move_target_path="/115网盘" if move_task_id else None,
        openlist_move_retry_requested=retry_requested,
    )


class FakeDetector:
    def __init__(self) -> None:
        self.calls = 0

    async def detect(self, share) -> DetectedShare:
        self.calls += 1
        return DetectedShare("quark_share", "share", share.password, share.raw_url, "high")


class FakeBridge:
    def __init__(self, store: AsyncInMemoryNetdiskRapidStore) -> None:
        self.store = store
        self.preview_calls = 0
        self.resolve_calls = 0
        self.release_calls = 0
        self.release_error: Exception | None = None

    async def inspect_first_file(self, detected: DetectedShare) -> OpenListMovePreview:
        self.preview_calls += 1
        return OpenListMovePreview("Movie.mkv", 100)

    async def resolve(self, detected: DetectedShare, *, owner_id: str) -> OpenListFallbackResult:
        self.resolve_calls += 1
        resource_id = "quark-saved:task-1"
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        await self.store.upsert_temp_resource(
            TemporaryResourceRecord(
                resource_id=resource_id,
                resource_type="provider_saved_share",
                provider="quark_share",
                mount_path="/夸克网盘/SubNotifyHub-Rapid-task",
                file_id="folder-1",
                source_identity="quark-share:source",
                expires_at=expires_at,
                cleanup_status="pending",
            )
        )
        await self.store.acquire_temp_resource(resource_id, owner_id, expires_at)

        async def release() -> None:
            self.release_calls += 1
            if self.release_error is not None:
                raise self.release_error

        return OpenListFallbackResult(
            source=source_object(),
            range_reader=None,
            release=release,
            resource_id=resource_id,
        )


class FakeAdapter:
    def __init__(self) -> None:
        self.calls: list[OpenListInput] = []

    async def object_for_input(self, source: OpenListInput) -> SourceObject:
        self.calls.append(source)
        return source_object(path=source.path or "/missing")


class FakeOpenListApi:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.existing = existing or {"/115网盘/Movie.mkv"}
        self.calls: list[str] = []

    async def get_path_item(self, path: str) -> dict[str, object]:
        self.calls.append(path)
        if path not in self.existing:
            raise NetdiskRapidError("OPENLIST_API_FAILED", "not found")
        return {"path": path, "name": path.rsplit("/", 1)[-1], "size": 100, "is_dir": False}


class FakeTargetResolver:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def resolve(self, target_cid: str) -> str:
        self.calls.append(target_cid)
        return "/115网盘"


class FakeMoveClient:
    def __init__(
        self,
        *,
        submitted_task: OpenListMoveTask | None = None,
        states: list[OpenListMoveTask] | None = None,
    ) -> None:
        self.submitted_task = submitted_task
        self.states = list(states or [])
        self.submit_calls: list[tuple[str, str]] = []
        self.info_calls: list[str] = []
        self.cancel_calls: list[str] = []
        self.retry_calls: list[str] = []

    async def submit(self, source_path: str, destination_dir: str) -> OpenListMoveSubmission:
        self.submit_calls.append((source_path, destination_dir))
        return OpenListMoveSubmission(self.submitted_task)

    async def info(self, task_id: str) -> OpenListMoveTask:
        self.info_calls.append(task_id)
        return self.states.pop(0)

    async def cancel(self, task_id: str) -> None:
        self.cancel_calls.append(task_id)

    async def retry(self, task_id: str) -> None:
        self.retry_calls.append(task_id)


def move_task(state: str, progress: float, *, error: str | None = None) -> OpenListMoveTask:
    return OpenListMoveTask("move-1", state, state, progress, 100, error)


def source_object(path: str = "/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv") -> SourceObject:
    return SourceObject(
        provider="quark_share",
        identity="quark-share:source",
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=100,
        is_dir=False,
        capability=SourceCapability(),
    )


async def owned_store(record: TransferTaskRecord) -> AsyncInMemoryNetdiskRapidStore:
    store = AsyncInMemoryNetdiskRapidStore()
    resource_id = record.owned_temp_resource_id
    if resource_id is not None:
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        await store.upsert_temp_resource(
            TemporaryResourceRecord(
                resource_id=resource_id,
                resource_type="provider_saved_share",
                provider="quark_share",
                mount_path="/夸克网盘/SubNotifyHub-Rapid-task",
                file_id="folder-1",
                source_identity="quark-share:source",
                expires_at=expires_at,
                cleanup_status="pending",
            )
        )
        await store.acquire_temp_resource(resource_id, record.task_id, expires_at)
    await store.create_task(record)
    return store


def build_executor(
    store: AsyncInMemoryNetdiskRapidStore,
    *,
    client: FakeMoveClient,
    api: FakeOpenListApi | None = None,
):
    detector = FakeDetector()
    bridge = FakeBridge(store)
    adapter = FakeAdapter()
    target = FakeTargetResolver()
    executor = executor_module().OpenListMoveExecutor(
        store=store,
        detector=detector,
        provider_bridges={"quark_share": bridge},
        openlist_adapter=adapter,
        openlist_api=api or FakeOpenListApi(),
        target_resolver=target,
        move_client=client,
        poll_interval=0,
    )
    return executor, detector, bridge, adapter, target


async def test_unconfirmed_quark_task_stops_before_save_or_move() -> None:
    record = make_record(confirmed=False)
    store = await owned_store(record)
    client = FakeMoveClient()
    executor, _detector, bridge, adapter, target = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.pending_reason == "openlist_move"
    assert result.pending_name == "Movie.mkv"
    assert result.pending_size == 100
    assert result.transfer_mode is TransferMode.OPENLIST_MOVE
    assert bridge.preview_calls == 1
    assert bridge.resolve_calls == 0
    assert adapter.calls == []
    assert target.calls == []
    assert client.submit_calls == []


async def test_can_handle_only_provider_share_or_explicitly_owned_path() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    executor, *_ = build_executor(store, client=FakeMoveClient())

    assert executor.can_handle(make_record()) is True
    assert executor.can_handle(make_record(owned_resource_id="quark-saved:selection-1")) is True
    assert executor.can_handle(replace(make_record(owned_resource_id=None), provider="openlist", source_type="openlist_path")) is False


async def test_confirmed_share_submits_once_persists_id_and_streams_progress() -> None:
    record = make_record(confirmed=True)
    store = await owned_store(record)
    client = FakeMoveClient(
        submitted_task=move_task("pending", 0),
        states=[move_task("running", 25), move_task("succeeded", 100)],
    )
    executor, _detector, bridge, adapter, target = build_executor(store, client=client)
    progress: list[tuple[TaskStatus, int, int]] = []

    result = await executor.execute(
        record,
        progress_sink=lambda status, done, total: progress.append((status, done, total)),
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert result.transfer_mode is TransferMode.OPENLIST_MOVE
    assert bridge.resolve_calls == 1
    assert adapter.calls == []
    assert target.calls == ["0"]
    assert client.submit_calls == [("/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv", "/115网盘")]
    assert progress == [(TaskStatus.MOVING, 0, 100), (TaskStatus.MOVING, 25, 100), (TaskStatus.MOVING, 100, 100)]
    saved = await store.get_task(record.task_id)
    assert saved.openlist_move_task_id == "move-1"
    assert saved.openlist_move_source_path == "/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv"
    assert saved.openlist_move_target_path == "/115网盘"
    assert saved.owned_temp_resource_id == "quark-saved:task-1"
    assert bridge.release_calls == 1


async def test_owned_selection_source_moves_without_preview_or_bridge_save() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=move_task("succeeded", 100))
    executor, detector, bridge, adapter, _target = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert detector.calls == 0
    assert bridge.preview_calls == 0
    assert bridge.resolve_calls == 0
    assert len(adapter.calls) == 1
    assert client.submit_calls == [(record.source_path, "/115网盘")]
    assert await store.has_active_temp_resource_owner(record.owned_temp_resource_id, record.task_id, datetime.now(UTC)) is False


async def test_persisted_move_id_resumes_polling_without_second_submit() -> None:
    path = "/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv"
    record = make_record(owned_resource_id="quark-saved:task-1", move_task_id="move-1", source_path=path)
    store = await owned_store(record)
    client = FakeMoveClient(states=[move_task("succeeded", 100)])
    executor, _detector, bridge, adapter, target = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert client.submit_calls == []
    assert client.info_calls == ["move-1"]
    assert bridge.resolve_calls == 0
    assert adapter.calls == []
    assert target.calls == []


async def test_synchronous_move_requires_visible_destination() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=None)
    api = FakeOpenListApi()
    executor, *_ = build_executor(store, client=client, api=api)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert client.info_calls == []
    assert api.calls == ["/115网盘/Movie.mkv", record.source_path]


async def test_synchronous_move_does_not_succeed_while_source_is_still_visible() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=None)
    api = FakeOpenListApi(existing={"/115网盘/Movie.mkv", record.source_path})
    executor, *_ = build_executor(store, client=client, api=api)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is False
    assert result.error_code == "OPENLIST_MOVE_SOURCE_STILL_PRESENT"


async def test_owned_source_requires_an_active_task_lease() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    await store.release_temp_resource_owner(record.owned_temp_resource_id, record.task_id)
    client = FakeMoveClient(submitted_task=move_task("succeeded", 100))
    executor, *_ = build_executor(store, client=client)

    with pytest.raises(NetdiskRapidError) as exc:
        await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert exc.value.code == "OPENLIST_MOVE_SOURCE_NOT_OWNED"
    assert client.submit_calls == []


async def test_component_prefix_is_not_enough_to_prove_source_ownership() -> None:
    record = make_record(
        owned_resource_id="quark-saved:selection-1",
        source_path="/夸克网盘/SubNotifyHub-Rapid-task-evil/Movie.mkv",
    )
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=move_task("succeeded", 100))
    executor, *_ = build_executor(store, client=client)

    with pytest.raises(NetdiskRapidError) as exc:
        await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert exc.value.code == "OPENLIST_MOVE_SOURCE_NOT_OWNED"
    assert client.submit_calls == []


async def test_failed_remote_task_does_not_retry_or_fall_back_implicitly() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=move_task("failed", 20, error="remote failed"))
    executor, *_ = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is False
    assert result.error_code == "OPENLIST_MOVE_TASK_FAILED"
    assert result.error_message == "remote failed"
    assert client.retry_calls == []


async def test_explicit_retry_reuses_same_remote_task_id_once() -> None:
    path = "/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv"
    record = make_record(
        owned_resource_id="quark-saved:task-1",
        move_task_id="move-1",
        source_path=path,
        run_no=2,
        retry_requested=True,
    )
    store = await owned_store(record)
    client = FakeMoveClient(states=[move_task("failed", 20), move_task("running", 50), move_task("succeeded", 100)])
    executor, *_ = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert client.retry_calls == ["move-1"]
    assert client.submit_calls == []
    assert (await store.get_task(record.task_id)).openlist_move_retry_requested is False


async def test_cancellation_cancels_bound_remote_task_once_and_waits_for_terminal() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(
        submitted_task=move_task("running", 10),
        states=[move_task("running", 20), move_task("cancelled", 20)],
    )
    executor, *_ = build_executor(store, client=client)

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: True)

    assert result.success is False
    assert result.error_code == "OPENLIST_MOVE_CANCELLED"
    assert client.cancel_calls == ["move-1"]
    assert client.info_calls == ["move-1", "move-1"]


async def test_success_without_visible_destination_is_not_reported_as_complete() -> None:
    record = make_record(owned_resource_id="quark-saved:selection-1")
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=move_task("succeeded", 100))
    executor, *_ = build_executor(store, client=client, api=FakeOpenListApi(existing={"/other"}))

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is False
    assert result.error_code == "OPENLIST_MOVE_TARGET_MISSING"


async def test_single_file_cleanup_failure_does_not_rewrite_move_success() -> None:
    record = make_record(confirmed=True)
    store = await owned_store(record)
    client = FakeMoveClient(submitted_task=move_task("succeeded", 100))
    executor, _detector, bridge, _adapter, _target = build_executor(store, client=client)
    bridge.release_error = RuntimeError("cleanup failed")

    result = await executor.execute(record, progress_sink=None, cancel_requested=lambda: False)

    assert result.success is True
    assert bridge.release_calls == 1
    saved = await store.get_task(record.task_id)
    assert saved.owned_temp_resource_id is not None
    assert await store.has_active_temp_resource_owner(saved.owned_temp_resource_id, record.task_id, datetime.now(UTC)) is False
