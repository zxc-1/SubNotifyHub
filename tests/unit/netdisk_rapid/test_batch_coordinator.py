from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.batch_coordinator import BatchExpansionWorker, BatchTransferCoordinator
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchStatus,
    BatchTaskPatch,
    HashBundle,
    SourceCapability,
    SourceDisposition,
    SourceObject,
    TaskStatus,
    TemporaryResourceRecord,
)
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.cancelled: list[str] = []

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueued.append(task_id)

    def request_cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)


class RecordingBatchWorker:
    def __init__(self, *, fail: bool = False) -> None:
        self.enqueued: list[str] = []
        self.fail = fail

    async def enqueue_batch(self, batch_id: str) -> None:
        self.enqueued.append(batch_id)
        if self.fail:
            raise RuntimeError("batch enqueue failed")


class FakePagedAdapter:
    def __init__(self) -> None:
        self.page_calls: list[tuple[str, int, int]] = []
        self.pages = {
            ("/movies", 1): OpenListPage((file("/movies/a.mkv"), directory("/movies/sub")), 1, 2, total=3),
            ("/movies", 2): OpenListPage((file("/movies/b.mkv"),), 2, 2, total=3),
            ("/movies/sub", 1): OpenListPage((file("/movies/sub/c.mkv"),), 1, 2, total=1),
        }

    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> OpenListPage:
        self.page_calls.append((path, page, per_page))
        return self.pages.get((path, page), OpenListPage((), page, per_page, total=0))


class MappingPageAdapter:
    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> dict[str, object]:
        return {"content": [file(f"{path}/a.mkv")], "page": page, "per_page": per_page}


class TextPageAdapter:
    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> str:
        return "content"


class NonePageAdapter:
    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> None:
        return None


class FalsePageAdapter:
    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> bool:
        return False


class ZeroPageAdapter:
    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> int:
        return 0


class BooleanItemPathAdapter:
    def __init__(self) -> None:
        self.converted_paths: list[str] = []

    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> OpenListPage:
        return OpenListPage(({"path": True, "name": "dirty.mkv", "size": 10},), page, per_page, total=1)

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
        self.converted_paths.append(path)
        return file(str(item.get("path") or path))


class StructuredItemPathAdapter:
    def __init__(self) -> None:
        self.converted_paths: list[str] = []

    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> OpenListPage:
        return OpenListPage(({"path": ["bad"], "name": "dirty.mkv", "size": 10},), page, per_page, total=1)

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
        self.converted_paths.append(path)
        return file(str(item.get("path") or path))


def file(path: str) -> SourceObject:
    return SourceObject(
        provider="openlist",
        identity=f"openlist:{path}",
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=10,
        is_dir=False,
        hashes=HashBundle(sha1="A" * 40, provenance="openlist"),
        capability=SourceCapability(can_read_range=True),
        link_url="https://download.invalid/a",
        link_headers={},
    )


def directory(path: str) -> SourceObject:
    return SourceObject(
        provider="openlist",
        identity=f"openlist:{path}",
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=0,
        is_dir=True,
        hashes=HashBundle(provenance="openlist"),
        capability=SourceCapability(can_list=True),
    )


async def setup_batch(
    options: RapidBatchOptions,
    *,
    adapter: object | None = None,
    default_per_page: object = 2,
):
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions(batch_max_concurrency=2))
    receipt = await service.submit_openlist_directory(path="/movies", target_cid="0", target_type="115_normal", options=options)
    coordinator = BatchTransferCoordinator(
        store=store,
        task_service=service,
        openlist_adapter=adapter or FakePagedAdapter(),
        default_per_page=default_per_page,
    )
    return coordinator, store, worker, receipt.batch_id


async def setup_managed_batch(*, adapter: object | None = None):
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    batch_worker = RecordingBatchWorker()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    resource = TemporaryResourceRecord(
        resource_id="openlist-dynamic:guangya_share:hash",
        resource_type="openlist_storage",
        provider="guangya_share",
        mount_path="/mount",
        file_id="storage-1",
        source_identity="guangya_share:hash",
        expires_at=expires_at,
        cleanup_status="pending",
    )
    await store.upsert_temp_resource(resource)
    service = NetdiskRapidTaskService(
        store=store,
        worker=worker,
        batch_worker=batch_worker,
        global_options=RapidGlobalOptions(batch_max_concurrency=2),
    )
    receipt = await service.submit_managed_openlist_directory(
        path="/mount/Season",
        target_cid="0",
        target_type="115_normal",
        options=RapidBatchOptions(recursive=True),
        provider="guangya_share",
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=1,
    )
    managed_adapter = adapter or FakePagedAdapter()
    if isinstance(managed_adapter, FakePagedAdapter):
        managed_adapter.pages = {
            ("/mount/Season", 1): OpenListPage((file("/mount/Season/a.mkv"),), 1, 2, total=1),
        }
    coordinator = BatchTransferCoordinator(
        store=store,
        task_service=service,
        openlist_adapter=managed_adapter,
        default_per_page=2,
    )
    return coordinator, store, worker, batch_worker, receipt.batch_id, resource


async def test_managed_batch_holds_mount_then_children_inherit_it() -> None:
    coordinator, store, worker, batch_worker, batch_id, resource = await setup_managed_batch()

    assert batch_worker.enqueued == [batch_id]
    assert await store.has_active_temp_resource_owner(resource.resource_id, batch_id, datetime.now(UTC)) is True

    await coordinator.start(batch_id)

    children, _ = await store.list_tasks(limit=10, cursor=None, status=None)
    assert len(children) == 1
    child = children[0]
    assert child.provider == "guangya_share"
    assert child.source_disposition is SourceDisposition.TEMPORARY_READONLY_MOUNT
    assert child.source_temp_resource_id == resource.resource_id
    assert await store.has_active_temp_resource_owner(resource.resource_id, child.task_id, datetime.now(UTC)) is True
    assert await store.has_active_temp_resource_owner(resource.resource_id, batch_id, datetime.now(UTC)) is False
    assert worker.enqueued == [child.task_id]


async def test_managed_batch_releases_batch_owner_when_expansion_fails() -> None:
    coordinator, store, _worker, _batch_worker, batch_id, resource = await setup_managed_batch(adapter=MappingPageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    assert await store.has_active_temp_resource_owner(resource.resource_id, batch_id, datetime.now(UTC)) is False


@pytest.mark.parametrize("status", [BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED])
async def test_managed_batch_releases_batch_owner_when_cancelled_before_expansion(status: BatchStatus) -> None:
    coordinator, store, worker, _batch_worker, batch_id, resource = await setup_managed_batch()
    await store.update_batch(batch_id, BatchTaskPatch(status=status))

    await coordinator.start(batch_id)

    assert await store.has_active_temp_resource_owner(resource.resource_id, batch_id, datetime.now(UTC)) is False
    assert worker.enqueued == []


async def test_managed_batch_releases_owner_when_enqueue_fails() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    resource = TemporaryResourceRecord(
        "openlist-dynamic:guangya_share:hash",
        "openlist_storage",
        "guangya_share",
        "/mount",
        "storage-1",
        "guangya_share:hash",
        expires_at,
        "pending",
    )
    await store.upsert_temp_resource(resource)
    batch_worker = RecordingBatchWorker(fail=True)
    service = NetdiskRapidTaskService(
        store=store,
        worker=RecordingWorker(),
        batch_worker=batch_worker,
        global_options=RapidGlobalOptions(),
    )

    with pytest.raises(RuntimeError, match="batch enqueue failed"):
        await service.submit_managed_openlist_directory(
            path="/mount/Season",
            target_cid="0",
            target_type="115_normal",
            options=RapidBatchOptions(),
            provider="guangya_share",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=1,
        )

    assert len(batch_worker.enqueued) == 1
    batch_id = batch_worker.enqueued[0]
    batch = await store.get_batch(batch_id)
    assert batch is not None
    assert batch.status is BatchStatus.FAILED
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.error_code == "BATCH_ENQUEUE_FAILED"
    assert await store.has_active_temp_resource_owner(resource.resource_id, batch_id, datetime.now(UTC)) is False


async def test_managed_batch_rejects_non_normalized_mount_path() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    resource = TemporaryResourceRecord(
        "openlist-dynamic:guangya_share:hash",
        "openlist_storage",
        "guangya_share",
        "/mount",
        "storage-1",
        "guangya_share:hash",
        expires_at,
        "pending",
    )
    await store.upsert_temp_resource(resource)
    batch_worker = RecordingBatchWorker()
    service = NetdiskRapidTaskService(
        store=store,
        worker=RecordingWorker(),
        batch_worker=batch_worker,
        global_options=RapidGlobalOptions(),
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await service.submit_managed_openlist_directory(
            path="/mount/Season/../../outside",
            target_cid="0",
            target_type="115_normal",
            options=RapidBatchOptions(),
            provider="guangya_share",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=1,
        )

    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert batch_worker.enqueued == []


async def test_batch_coordinator_paginates_and_skips_directories_when_non_recursive() -> None:
    coordinator, store, worker, batch_id = await setup_batch(RapidBatchOptions(recursive=False, concurrency=99))

    await coordinator.start(batch_id)

    items = await store.list_batch_items(batch_id)
    assert [item.source_path for item in items] == ["/movies/a.mkv", "/movies/sub", "/movies/b.mkv"]
    assert [item.status for item in items] == [TaskStatus.PENDING, TaskStatus.SKIPPED, TaskStatus.PENDING]
    assert [item.error_code for item in items] == [None, "BATCH_CHILD_DIRECTORY_SKIPPED", None]
    assert len(worker.enqueued) == 2
    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.COMPLETED
    assert batch.total_count == 3
    assert batch.discovered_count == 3
    assert batch.runnable_count == 2
    assert batch.skipped_count == 1
    assert batch.status is BatchStatus.RUNNING


async def test_batch_coordinator_recursive_expands_subdirectories_and_dedupes_on_resume() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(recursive=True, concurrency=2))

    await coordinator.start(batch_id)
    await coordinator.start(batch_id)

    items = await store.list_batch_items(batch_id)
    assert [item.source_path for item in items] == ["/movies/a.mkv", "/movies/sub/c.mkv", "/movies/b.mkv"]
    assert len(items) == 3
    assert all(item.status is TaskStatus.PENDING for item in items)


async def test_batch_coordinator_sets_partial_success_aggregate() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(recursive=False, concurrency=2))
    await coordinator.start(batch_id)
    items = list(await store.list_batch_items(batch_id))
    await store.upsert_batch_item(items[0].__class__(**{**items[0].__dict__, "status": TaskStatus.SUCCESS}))
    await store.upsert_batch_item(items[2].__class__(**{**items[2].__dict__, "status": TaskStatus.FAILED, "error_code": "ERR"}))

    await coordinator.recompute_batch_status(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.status is BatchStatus.PARTIAL_SUCCESS
    assert batch.success_count == 1
    assert batch.failed_count == 1
    assert batch.skipped_count == 1


async def test_batch_coordinator_treats_nonnumeric_default_per_page_as_default() -> None:
    coordinator, _store, _worker, _batch_id = await setup_batch(
        RapidBatchOptions(),
        adapter=FakePagedAdapter(),
        default_per_page="abc",
    )

    assert coordinator.default_per_page == 100


async def test_batch_coordinator_treats_boolean_default_per_page_as_default() -> None:
    coordinator, _store, _worker, _batch_id = await setup_batch(
        RapidBatchOptions(),
        adapter=FakePagedAdapter(),
        default_per_page=True,
    )

    assert coordinator.default_per_page == 100


async def test_batch_coordinator_rejects_mapping_page_payload_before_iterating_keys() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=MappingPageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.status is BatchStatus.FAILED
    assert batch.error_code == "BATCH_EXPANSION_FAILED"
    assert "OPENLIST_RESPONSE_INVALID" in (batch.error_message or "")


async def test_batch_coordinator_rejects_string_page_payload_before_iterating_characters() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=TextPageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.status is BatchStatus.FAILED
    assert batch.error_code == "BATCH_EXPANSION_FAILED"
    assert "OPENLIST_RESPONSE_INVALID" in (batch.error_message or "")


async def test_batch_coordinator_rejects_none_page_payload_instead_of_treating_it_empty() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=NonePageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.status is BatchStatus.FAILED
    assert batch.error_code == "BATCH_EXPANSION_FAILED"
    assert "OPENLIST_RESPONSE_INVALID" in (batch.error_message or "")


async def test_batch_coordinator_rejects_false_page_payload_instead_of_treating_it_empty() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=FalsePageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.status is BatchStatus.FAILED
    assert batch.error_code == "BATCH_EXPANSION_FAILED"
    assert "OPENLIST_RESPONSE_INVALID" in (batch.error_message or "")


async def test_batch_coordinator_rejects_zero_page_payload_instead_of_treating_it_empty() -> None:
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=ZeroPageAdapter())

    with pytest.raises(NetdiskRapidError, match="OpenList list response items are invalid"):
        await coordinator.start(batch_id)

    batch = await store.get_batch(batch_id)
    assert batch.expansion_status is BatchExpansionStatus.FAILED
    assert batch.status is BatchStatus.FAILED
    assert batch.error_code == "BATCH_EXPANSION_FAILED"
    assert "OPENLIST_RESPONSE_INVALID" in (batch.error_message or "")


async def test_batch_coordinator_ignores_boolean_page_item_path() -> None:
    adapter = BooleanItemPathAdapter()
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=adapter)

    await coordinator.start(batch_id)

    items = await store.list_batch_items(batch_id)
    assert adapter.converted_paths == ["/movies"]
    assert [item.source_path for item in items] == ["/movies"]


async def test_batch_coordinator_ignores_nonstring_page_item_path() -> None:
    adapter = StructuredItemPathAdapter()
    coordinator, store, _worker, batch_id = await setup_batch(RapidBatchOptions(), adapter=adapter)

    await coordinator.start(batch_id)

    items = await store.list_batch_items(batch_id)
    assert adapter.converted_paths == ["/movies"]
    assert [item.source_path for item in items] == ["/movies"]


async def test_batch_expansion_worker_runs_submitted_directory_in_background() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions(batch_max_concurrency=2))
    coordinator = BatchTransferCoordinator(
        store=store,
        task_service=service,
        openlist_adapter=FakePagedAdapter(),
        default_per_page=2,
    )
    batch_worker = BatchExpansionWorker(coordinator=coordinator)
    service.batch_worker = batch_worker

    await batch_worker.start()
    receipt = await service.submit_openlist_directory(path="/movies", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    await batch_worker.join()
    await batch_worker.drain_or_cancel()

    batch = await store.get_batch(receipt.batch_id)
    items = await store.list_batch_items(receipt.batch_id)
    assert batch.expansion_status is BatchExpansionStatus.COMPLETED
    assert [item.source_path for item in items] == ["/movies/a.mkv", "/movies/sub", "/movies/b.mkv"]
    assert worker.enqueued


async def test_batch_expansion_worker_continues_after_unhandled_exception() -> None:
    seen: list[str] = []

    class TransportFailure(Exception):
        pass

    class Coordinator:
        async def start(self, batch_id: str) -> None:
            if batch_id == "batch-1":
                raise TransportFailure("openlist transport failed")
            seen.append(batch_id)

    batch_worker = BatchExpansionWorker(coordinator=Coordinator())
    await batch_worker.start()
    await batch_worker.enqueue_batch("batch-1")
    await batch_worker.enqueue_batch("batch-2")
    await asyncio.wait_for(batch_worker.join(), timeout=1)
    await batch_worker.drain_or_cancel()

    assert seen == ["batch-2"]
    assert "batch-1" in batch_worker.last_errors
