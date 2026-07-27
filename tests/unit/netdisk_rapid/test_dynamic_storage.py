from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

import services.netdisk_rapid.dynamic_storage as dynamic_storage
from services.netdisk_rapid.dynamic_storage import (
    DynamicOpenListStorageManager,
    TempResourceCleanupService,
)
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, HashBundle, SourceCapability, SourceObject, TemporaryResourceRecord
from services.netdisk_rapid.openlist_capabilities import OpenListProviderCapability
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeAdapter:
    def __init__(self) -> None:
        self.created: list[DetectedShare] = []
        self.deleted: list[str] = []
        self.delete_errors: list[Exception] = []

    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        self.created.append(detected)
        return TemporaryResourceRecord(
            resource_id=f"upstream-{len(self.created)}",
            resource_type="openlist_storage",
            provider=detected.provider,
            mount_path=f"/tmp/{detected.share_id}",
            file_id=None,
            source_identity=detected.share_id,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            cleanup_status="pending",
        )

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        return {
            "name": "a.mkv",
            "path": f"{temporary.mount_path}/a.mkv",
            "size": 6,
            "hashinfo": "sha1:" + "A" * 40,
            "raw_url": "https://download.invalid/a.mkv",
        }

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        self.deleted.append(temporary.resource_id)
        if self.delete_errors:
            raise self.delete_errors.pop(0)

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
        return SourceObject(
            provider="openlist",
            identity=f"openlist:{path}",
            path=str(item["path"]),
            name=str(item["name"]),
            size=int(item["size"]),
            is_dir=False,
            hashes=HashBundle(sha1="A" * 40, provenance="openlist"),
            capability=SourceCapability(can_read_range=True),
            link_url=str(item["raw_url"]),
            link_headers={},
        )

    async def range_reader_for(self, source: SourceObject):
        return None


class FakeCapabilityGateway:
    def __init__(self, *, mode: str = "ready") -> None:
        self.mode = mode
        self.providers: list[str] = []

    async def require_temporary_storage(self, provider: str):
        self.providers.append(provider)
        if self.mode == "not_configured":
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "请在 OpenList 配置夸克驱动")
        if self.mode == "legacy":
            return None
        return OpenListProviderCapability(provider, True, True)


def detected(provider: str = "quark_share", share_id: str = "qid") -> DetectedShare:
    return DetectedShare(provider, share_id, None, f"https://example.invalid/s/{share_id}", "high")


def build_manager(
    *,
    store: AsyncInMemoryNetdiskRapidStore | None = None,
    adapter: FakeAdapter | None = None,
    capability_gateway: FakeCapabilityGateway | None = None,
    ttl_seconds: object = 3600,
    owner_lease_seconds: int | None = None,
) -> DynamicOpenListStorageManager:
    kwargs = {
        "store": store or AsyncInMemoryNetdiskRapidStore(),
        "adapter": adapter or FakeAdapter(),
        "capability_gateway": capability_gateway or FakeCapabilityGateway(),
        "ttl_seconds": ttl_seconds,
    }
    if owner_lease_seconds is not None:
        kwargs["owner_lease_seconds"] = owner_lease_seconds
    return DynamicOpenListStorageManager(**kwargs)


async def test_dynamic_manager_checks_capability_before_create() -> None:
    gateway = FakeCapabilityGateway(mode="not_configured")
    adapter = FakeAdapter()
    subject = build_manager(
        store=AsyncInMemoryNetdiskRapidStore(),
        adapter=adapter,
        capability_gateway=gateway,
        ttl_seconds=3600,
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.acquire(detected(), owner_id="task-1")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert gateway.providers == ["quark_share"]
    assert adapter.created == []


async def test_dynamic_manager_legacy_mode_attempts_create() -> None:
    adapter = FakeAdapter()
    subject = build_manager(
        store=AsyncInMemoryNetdiskRapidStore(),
        adapter=adapter,
        capability_gateway=FakeCapabilityGateway(mode="legacy"),
        ttl_seconds=3600,
    )

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.source.path == "/tmp/qid/a.mkv"
    assert len(adapter.created) == 1


class FailFirstReadAdapter(FakeAdapter):
    def __init__(self, *, delete_error: Exception | None = None) -> None:
        super().__init__()
        self.deleted_storage_ids: list[int] = []
        self.delete_error = delete_error

    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        created = await super().create_temporary_storage(detected)
        return replace(created, resource_id="17")

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        raise RuntimeError("first item read failed")

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        self.deleted_storage_ids.append(int(temporary.file_id or "0"))
        if self.delete_error is not None:
            raise self.delete_error


async def test_new_storage_is_rolled_back_when_first_item_initialization_fails() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailFirstReadAdapter()
    subject = build_manager(store=store, adapter=adapter)

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.acquire(detected(), owner_id="task-1")

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert adapter.deleted_storage_ids == [17]
    resource_id = dynamic_storage.dynamic_resource_id_for(detected())
    resource = await store.get_temp_resource(resource_id)
    assert resource is not None and resource.cleanup_status == "done"
    assert await store.has_active_temp_resource_owner(resource_id, "task-1", datetime.now(UTC)) is False


async def test_new_storage_rollback_failure_is_recorded_and_reported() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailFirstReadAdapter(delete_error=RuntimeError("rollback delete failed"))
    subject = build_manager(store=store, adapter=adapter)

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.acquire(detected(), owner_id="task-1")

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED"
    resource = await store.get_temp_resource(dynamic_storage.dynamic_resource_id_for(detected()))
    assert resource is not None
    assert resource.cleanup_status == "failed"
    assert resource.cleanup_attempt_count == 1


async def test_reused_storage_failure_does_not_delete_another_owners_storage() -> None:
    class FailSecondReadAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.read_count = 0

        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            self.read_count += 1
            if self.read_count == 2:
                raise RuntimeError("reused storage read failed")
            return await super().get_dynamic_share_item(temporary)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailSecondReadAdapter()
    subject = build_manager(store=store, adapter=adapter)
    first = await subject.acquire(detected(), owner_id="task-1")

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.acquire(detected(), owner_id="task-2")

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert adapter.deleted == []
    assert await store.has_active_temp_resource_owner(first.temporary.resource_id, "task-1", datetime.now(UTC)) is True
    assert await store.has_active_temp_resource_owner(first.temporary.resource_id, "task-2", datetime.now(UTC)) is False
    assert (await store.get_temp_resource(first.temporary.resource_id)).cleanup_status == "pending"


async def test_creator_rollback_does_not_delete_storage_acquired_by_concurrent_owner() -> None:
    class BarrierAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.first_read_started = asyncio.Event()
            self.allow_first_failure = asyncio.Event()
            self.read_count = 0

        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            self.read_count += 1
            if self.read_count == 1:
                self.first_read_started.set()
                await self.allow_first_failure.wait()
                raise RuntimeError("creator initialization failed")
            return await super().get_dynamic_share_item(temporary)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BarrierAdapter()
    subject = build_manager(store=store, adapter=adapter)
    creator = asyncio.create_task(subject.acquire(detected(), owner_id="task-creator"))
    await adapter.first_read_started.wait()

    reused = await subject.acquire(detected(), owner_id="task-reused")
    adapter.allow_first_failure.set()
    with pytest.raises(NetdiskRapidError) as exc:
        await creator

    assert exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED"
    assert adapter.deleted == []
    resource_id = reused.temporary.resource_id
    assert await store.has_active_temp_resource_owner(resource_id, "task-creator", datetime.now(UTC)) is False
    assert await store.has_active_temp_resource_owner(resource_id, "task-reused", datetime.now(UTC)) is True
    assert (await store.get_temp_resource(resource_id)).cleanup_status == "pending"


async def test_last_failed_initializer_rolls_back_storage_after_creator_failed_with_concurrent_owner() -> None:
    class DoubleFailureBarrierAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.creator_read_started = asyncio.Event()
            self.reuser_read_started = asyncio.Event()
            self.allow_creator_failure = asyncio.Event()
            self.allow_reuser_failure = asyncio.Event()
            self.read_count = 0

        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            self.read_count += 1
            if self.read_count == 1:
                self.creator_read_started.set()
                await self.allow_creator_failure.wait()
                raise RuntimeError("creator initialization failed")
            self.reuser_read_started.set()
            await self.allow_reuser_failure.wait()
            raise RuntimeError("reuser initialization failed")

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = DoubleFailureBarrierAdapter()
    subject = build_manager(store=store, adapter=adapter)
    creator = asyncio.create_task(subject.acquire(detected(), owner_id="task-creator"))
    await adapter.creator_read_started.wait()
    reuser = asyncio.create_task(subject.acquire(detected(), owner_id="task-reuser"))
    await adapter.reuser_read_started.wait()

    adapter.allow_creator_failure.set()
    with pytest.raises(NetdiskRapidError, match="creator initialization failed"):
        await creator
    assert adapter.deleted == []

    adapter.allow_reuser_failure.set()
    with pytest.raises(NetdiskRapidError, match="reuser initialization failed"):
        await reuser

    resource_id = dynamic_storage.dynamic_resource_id_for(detected())
    resource = await store.get_temp_resource(resource_id)
    assert adapter.deleted == [resource_id]
    assert resource is not None and resource.cleanup_status == "done"
    assert await store.has_active_temp_resource_owners(resource_id, datetime.now(UTC)) is False


async def test_acquire_immediately_recreates_storage_after_rollback_marked_done() -> None:
    class FailFirstReadOnceAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.read_count = 0

        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            self.read_count += 1
            if self.read_count == 1:
                raise RuntimeError("first item read failed")
            return await super().get_dynamic_share_item(temporary)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailFirstReadOnceAdapter()
    subject = build_manager(store=store, adapter=adapter)

    with pytest.raises(NetdiskRapidError):
        await subject.acquire(detected(), owner_id="task-1")
    lease = await subject.acquire(detected(), owner_id="task-2")

    assert len(adapter.created) == 2
    assert adapter.deleted == [dynamic_storage.dynamic_resource_id_for(detected())]
    assert lease.temporary.file_id == "upstream-2"
    assert (await store.get_temp_resource(lease.temporary.resource_id)).cleanup_status == "pending"


async def test_failed_rollback_record_is_not_reused_or_overwritten() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailFirstReadAdapter(delete_error=RuntimeError("rollback delete failed"))
    subject = build_manager(store=store, adapter=adapter)

    with pytest.raises(NetdiskRapidError) as first_exc:
        await subject.acquire(detected(), owner_id="task-1")
    with pytest.raises(NetdiskRapidError) as second_exc:
        await subject.acquire(detected(), owner_id="task-2")

    assert first_exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED"
    assert second_exc.value.code == "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED"
    assert len(adapter.created) == 1
    resource = await store.get_temp_resource(dynamic_storage.dynamic_resource_id_for(detected()))
    assert resource is not None and resource.cleanup_status == "failed"
    assert await store.has_active_temp_resource_owner(resource.resource_id, "task-2", datetime.now(UTC)) is False


async def test_dynamic_resource_id_is_stable_and_contains_no_share_secret_or_template_suffix() -> None:
    item = detected(share_id="raw-secret-share-id")

    resource_id = dynamic_storage.dynamic_resource_id_for(item)

    assert resource_id == dynamic_storage.dynamic_resource_id_for(item)
    assert resource_id.startswith("openlist-dynamic:quark_share:")
    assert "raw-secret-share-id" not in resource_id
    assert resource_id.count(":") == 2


async def test_dynamic_manager_uses_deterministic_resource_id_and_creates_once_for_two_owners() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(
        store=store,
        adapter=adapter,
        ttl_seconds=3600,
        owner_lease_seconds=10800,
    )

    first = await subject.acquire(detected(), owner_id="task-1")
    second = await subject.acquire(detected(), owner_id="task-2")

    assert first.temporary.resource_id == second.temporary.resource_id
    assert first.temporary.resource_id.startswith("openlist-dynamic:quark_share:")
    assert first.temporary.resource_id.count(":") == 2
    assert first.temporary.source_identity == f"quark_share:{first.temporary.resource_id}"
    assert len(adapter.created) == 1
    assert first.source.path == "/tmp/qid/a.mkv"

    await subject.release(first.temporary.resource_id, "task-1", first.temporary.lifecycle_version)
    due = await store.list_due_temp_resources(datetime.now(UTC) + timedelta(hours=2), limit=10)
    assert due == ()


async def test_dynamic_fallback_exposes_resource_id_and_store_can_query_any_active_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = build_manager(store=store, adapter=adapter, ttl_seconds=3600)
    fallback = OpenListFallbackResolver(adapter=adapter, dynamic_manager=manager)

    result = await fallback.resolve_dynamic_share(detected(), owner_id="task-1")

    assert result.resource_id is not None
    assert await store.has_active_temp_resource_owners(result.resource_id, datetime.now(UTC)) is True
    await manager.release(result.resource_id, "task-1", result.lifecycle_version)
    assert await store.has_active_temp_resource_owners(result.resource_id, datetime.now(UTC)) is False


async def test_dynamic_manager_lists_level_reusing_single_mount_for_two_calls() -> None:
    class ListingAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.listed: list[str] = []

        async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
            self.listed.append(path)
            return [
                SourceObject(
                    provider="openlist",
                    identity=f"openlist:{path}/b.mkv",
                    path=f"{path}/b.mkv",
                    name="b.mkv",
                    size=200,
                    is_dir=False,
                    capability=SourceCapability(can_read_range=True),
                    link_url="https://download.invalid/b",
                ),
                SourceObject(
                    provider="openlist",
                    identity=f"openlist:{path}/season1",
                    path=f"{path}/season1",
                    name="season1",
                    size=0,
                    is_dir=True,
                ),
                SourceObject(
                    provider="openlist",
                    identity=f"openlist:{path}/a.mkv",
                    path=f"{path}/a.mkv",
                    name="a.mkv",
                    size=100,
                    is_dir=False,
                    capability=SourceCapability(can_read_range=True),
                    link_url="https://download.invalid/a",
                ),
            ]

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = ListingAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    root = await subject.list_level(detected(), owner_id="probe-1")
    names = [entry.name for entry in root.listing.entries]
    assert names == ["a.mkv", "b.mkv", "season1"]
    by_name = {entry.name: entry for entry in root.listing.entries}
    assert by_name["season1"].is_dir is True
    assert by_name["season1"].ref.endswith("/season1")
    assert by_name["a.mkv"].size == 100
    assert root.listing.total == 3

    # 钻入子目录：复用同一挂载，不再 create_temporary_storage。
    sub = await subject.list_level(detected(), owner_id="probe-1", path=by_name["season1"].ref)
    assert [entry.name for entry in sub.listing.entries] == ["a.mkv", "b.mkv", "season1"]
    assert len(adapter.created) == 1
    assert adapter.listed[0] == root.temporary.mount_path
    assert adapter.listed[1] == by_name["season1"].ref


@pytest.mark.parametrize("operation", ["list_level", "preview_directory"])
async def test_new_storage_is_rolled_back_when_first_directory_list_fails(operation: str) -> None:
    class FailFirstListAdapter(FailFirstReadAdapter):
        async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
            raise RuntimeError("first directory list failed")

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FailFirstListAdapter()
    subject = build_manager(store=store, adapter=adapter)

    with pytest.raises(RuntimeError, match="first directory list failed"):
        await getattr(subject, operation)(detected(), owner_id="probe-1")

    assert adapter.deleted_storage_ids == [17]
    resource_id = dynamic_storage.dynamic_resource_id_for(detected())
    resource = await store.get_temp_resource(resource_id)
    assert resource is not None and resource.cleanup_status == "done"
    assert await store.has_active_temp_resource_owner(resource_id, "probe-1", datetime.now(UTC)) is False


async def test_dynamic_manager_preview_directory_counts_files_recursively() -> None:
    # 整传预览：只读递归遍历挂载内目录，数出文件数/总字节，复用同一挂载不建任务。
    class TreeAdapter(FakeAdapter):
        """目录树：root 有 a.mkv(100)、season1/(目录)；season1 内有 b.mkv(200)、extras/(目录)；extras 内 c.mkv(300)。"""

        def __init__(self) -> None:
            super().__init__()
            self.listed: list[str] = []

        def _file(self, path: str, name: str, size: int) -> SourceObject:
            return SourceObject(
                provider="openlist",
                identity=f"openlist:{path}/{name}",
                path=f"{path}/{name}",
                name=name,
                size=size,
                is_dir=False,
                capability=SourceCapability(can_read_range=True),
                link_url=f"https://download.invalid/{name}",
            )

        def _dir(self, path: str, name: str) -> SourceObject:
            return SourceObject(provider="openlist", identity=f"openlist:{path}/{name}", path=f"{path}/{name}", name=name, size=0, is_dir=True)

        async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
            self.listed.append(path)
            if path.endswith("/season1"):
                return [self._file(path, "b.mkv", 200), self._dir(path, "extras")]
            if path.endswith("/extras"):
                return [self._file(path, "c.mkv", 300)]
            return [self._file(path, "a.mkv", 100), self._dir(path, "season1")]

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = TreeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    file_count, total_bytes, truncated = await subject.preview_directory(detected(), owner_id="probe-1", path="/tmp/qid")

    assert file_count == 3
    assert total_bytes == 600
    assert truncated is False
    assert len(adapter.created) == 1  # 复用挂载，不重复 create


async def test_dynamic_manager_preview_directory_truncates_at_max_entries() -> None:
    # 病态大目录：达到 max_entries 上限即停并置 truncated=True，避免预览把探测拖垮。
    class WideAdapter(FakeAdapter):
        async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
            return [
                SourceObject(
                    provider="openlist",
                    identity=f"openlist:{path}/f{i}.mkv",
                    path=f"{path}/f{i}.mkv",
                    name=f"f{i}.mkv",
                    size=10,
                    is_dir=False,
                    capability=SourceCapability(can_read_range=True),
                    link_url=f"https://download.invalid/f{i}",
                )
                for i in range(50)
            ]

    subject = build_manager(store=AsyncInMemoryNetdiskRapidStore(), adapter=WideAdapter(), ttl_seconds=3600)

    file_count, _total_bytes, truncated = await subject.preview_directory(detected(), owner_id="probe-1", path="/tmp/qid", max_entries=10)

    assert truncated is True
    assert file_count <= 10


async def test_reusing_mount_renews_resource_expiry_to_cover_owner_lease_no_orphan() -> None:
    # M1 回归：复用未过期挂载时，resource.expires_at 必须被续到 >= owner 租约。
    # 否则 resource 先于 owner 过期 → 下次 acquire 重建挂载并覆盖记录，旧挂载因 owner 租约
    # 仍 active 永不被清理服务回收 → OpenList 侧孤儿泄漏。
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    # owner 租约(10800s) 远长于初始 resource ttl(3600s)，触发续期分支。
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600, owner_lease_seconds=10800)

    first = await subject.acquire(detected(), owner_id="task-1")
    resource_id = first.temporary.resource_id
    stored = await store.get_temp_resource(resource_id)
    lease_floor = datetime.now(UTC) + timedelta(seconds=10800 - 60)
    assert stored.expires_at >= lease_floor  # 续期后 resource 覆盖 owner 租约

    # 第二次 acquire 复用同一挂载，绝不重建（无孤儿）。
    second = await subject.acquire(detected(), owner_id="task-2")
    assert second.temporary.resource_id == resource_id
    assert len(adapter.created) == 1


async def test_dynamic_manager_recreates_expired_storage_before_leasing() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)
    resource_id = dynamic_storage.dynamic_resource_id_for(detected())
    expired = TemporaryResourceRecord(
        resource_id=resource_id,
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/expired",
        file_id="upstream-old",
        source_identity="quark_share:expired",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
        cleanup_status="pending",
    )
    await store.upsert_temp_resource(expired)

    acquired = await subject.acquire(detected(), owner_id="task-1")

    assert len(adapter.created) == 1
    assert acquired.temporary.file_id == "upstream-1"
    assert acquired.temporary.expires_at > datetime.now(UTC)
    assert acquired.source.path == "/tmp/qid/a.mkv"


async def test_dynamic_manager_treats_nonnumeric_ttl_as_minimum() -> None:
    subject = build_manager(
        store=AsyncInMemoryNetdiskRapidStore(),
        adapter=FakeAdapter(),
        ttl_seconds="abc",
    )

    assert subject.ttl_seconds == 60
    assert subject.owner_lease_seconds == 60


async def test_cleanup_deletes_expired_resource_without_active_owner_and_marks_404_done() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=60)
    acquired = await subject.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await subject.release(expired.resource_id, "task-1", expired.lifecycle_version)
    adapter.delete_errors.append(NetdiskRapidError("OPENLIST_STORAGE_NOT_FOUND", "not found"))

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size=10).run_once(datetime.now(UTC))

    assert cleaned == 1
    record = await store.get_temp_resource(expired.resource_id)
    assert record.cleanup_status == "done"


async def test_dynamic_acquire_cannot_rebuild_while_expired_resource_cleanup_is_deleting() -> None:
    class BlockingDeleteAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.delete_started = asyncio.Event()
            self.allow_delete = asyncio.Event()

        async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
            self.delete_started.set()
            await self.allow_delete.wait()
            await super().delete_temporary_storage(temporary)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BlockingDeleteAdapter()
    manager = build_manager(store=store, adapter=adapter, ttl_seconds=3600)
    lease = await manager.acquire(detected(), owner_id="task-old")
    await manager.release(lease.temporary.resource_id, "task-old", lease.temporary.lifecycle_version)
    await store.upsert_temp_resource(replace(await store.get_temp_resource(lease.temporary.resource_id), expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    cleanup = TempResourceCleanupService(store=store, adapter=adapter, batch_size=10)
    cleanup_task = asyncio.create_task(cleanup.run_once())
    await adapter.delete_started.wait()

    with pytest.raises(NetdiskRapidError):
        await manager.acquire(detected(), owner_id="task-new")

    assert len(adapter.created) == 1
    assert await store.has_active_temp_resource_owner(lease.temporary.resource_id, "task-new", datetime.now(UTC)) is False
    adapter.allow_delete.set()
    assert await cleanup_task == 1
    assert (await store.get_temp_resource(lease.temporary.resource_id)).cleanup_status == "done"
    assert adapter.deleted == [lease.temporary.resource_id]


async def test_cleanup_service_treats_nonnumeric_batch_size_as_one() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=60)
    acquired = await subject.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await subject.release(expired.resource_id, "task-1", expired.lifecycle_version)

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size="abc").run_once(datetime.now(UTC))

    assert cleaned == 1
    assert adapter.deleted == [expired.resource_id]


async def test_cleanup_failure_increments_attempts_and_redacts_error() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=60)
    acquired = await subject.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await subject.release(expired.resource_id, "task-1", expired.lifecycle_version)
    adapter.delete_errors.append(RuntimeError("boom Bearer secret-token"))

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size=10).run_once(datetime.now(UTC))

    assert cleaned == 0
    record = await store.get_temp_resource(expired.resource_id)
    assert record.cleanup_status == "failed"
    assert record.cleanup_attempt_count == 1
    assert "secret-token" not in record.last_error


class SlowCreateAdapter(FakeAdapter):
    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        import asyncio

        await asyncio.sleep(0)
        return await super().create_temporary_storage(detected)


async def test_dynamic_manager_ignores_boolean_item_path_and_uses_mount_path() -> None:
    class BooleanPathAdapter(FakeAdapter):
        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            item = await super().get_dynamic_share_item(temporary)
            item["path"] = True
            return item

        def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
            source = super().source_object_from_item(path, {**item, "path": path})
            return source

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BooleanPathAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.source.path == lease.temporary.mount_path


async def test_dynamic_manager_ignores_nonstring_item_path_and_uses_mount_path() -> None:
    class NonStringPathAdapter(FakeAdapter):
        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            item = await super().get_dynamic_share_item(temporary)
            item["path"] = ["bad", "path"]
            return item

        def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
            return super().source_object_from_item(path, {**item, "path": path})

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = NonStringPathAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.source.path == lease.temporary.mount_path


async def test_dynamic_manager_treats_boolean_mount_path_as_missing() -> None:
    class BooleanMountAdapter(FakeAdapter):
        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            created = await super().create_temporary_storage(detected)
            return replace(created, mount_path=True)

        async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
            item = await super().get_dynamic_share_item(replace(temporary, mount_path="/ignored"))
            item["path"] = True
            return item

        def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
            return super().source_object_from_item(path, {**item, "path": path})

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BooleanMountAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.temporary.mount_path is None
    assert lease.source.path == "/"


async def test_dynamic_manager_treats_blank_upstream_resource_id_as_missing() -> None:
    class BlankResourceAdapter(FakeAdapter):
        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            created = await super().create_temporary_storage(detected)
            return replace(created, resource_id="  ")

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BlankResourceAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.temporary.file_id is None
    assert lease.temporary.resource_id.startswith("openlist-dynamic:quark_share:")


async def test_dynamic_manager_treats_nonstring_upstream_resource_id_as_missing() -> None:
    class NonStringResourceAdapter(FakeAdapter):
        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            created = await super().create_temporary_storage(detected)
            return replace(created, resource_id=True)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = NonStringResourceAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    lease = await subject.acquire(detected(), owner_id="task-1")

    assert lease.temporary.file_id is None
    assert lease.temporary.resource_id.startswith("openlist-dynamic:quark_share:")


async def test_dynamic_manager_concurrent_acquire_creates_storage_once() -> None:
    import asyncio

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = SlowCreateAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=3600)

    first, second = await asyncio.gather(
        subject.acquire(detected(), owner_id="task-1"),
        subject.acquire(detected(), owner_id="task-2"),
    )

    assert first.temporary.resource_id == second.temporary.resource_id
    assert len(adapter.created) == 1


async def test_two_managers_with_distinct_persistent_stores_reserve_before_external_create(tmp_path) -> None:
    class BlockingCreateAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.create_calls = 0
            self.first_create_started = asyncio.Event()
            self.allow_first_create = asyncio.Event()

        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            self.create_calls += 1
            if self.create_calls == 1:
                self.first_create_started.set()
                await self.allow_first_create.wait()
            return await super().create_temporary_storage(detected)

    db_path = tmp_path / "creation-reservation.db"
    adapter = BlockingCreateAdapter()
    first_manager = build_manager(store=PersistentNetdiskRapidStore(db_path), adapter=adapter)
    second_manager = build_manager(store=PersistentNetdiskRapidStore(db_path), adapter=adapter)
    first_task = asyncio.create_task(first_manager.acquire(detected(), owner_id="task-first"))
    await adapter.first_create_started.wait()
    second_error = None
    try:
        await second_manager.acquire(detected(), owner_id="task-second")
    except NetdiskRapidError as exc:
        second_error = exc
    finally:
        adapter.allow_first_create.set()
    first = await first_task

    assert second_error is not None
    assert second_error.code == "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS"
    assert adapter.create_calls == 1
    assert first.temporary.file_id == "upstream-1"


async def test_dynamic_registration_failure_compensates_with_original_upstream_storage_id() -> None:
    class FailingRegistrationStore(AsyncInMemoryNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("registration failed")

        async def upsert_temp_resource_and_acquire(self, *args, **kwargs):
            raise RuntimeError("registration failed")

    class OriginalIdAdapter(FakeAdapter):
        async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
            self.deleted.append(temporary.resource_id)

    adapter = OriginalIdAdapter()
    subject = build_manager(store=FailingRegistrationStore(), adapter=adapter)

    with pytest.raises(RuntimeError, match="registration failed"):
        await subject.acquire(detected(), owner_id="task-1")

    assert adapter.deleted == ["upstream-1"]


async def test_dynamic_failed_compensation_persists_retryable_sanitized_orphan_evidence() -> None:
    class FailingRegistrationStore(AsyncInMemoryNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("registration failed")

    store = FailingRegistrationStore()
    adapter = FakeAdapter()
    adapter.delete_errors.append(RuntimeError("Bearer Cookie=secret"))
    subject = build_manager(store=store, adapter=adapter)
    share = detected()
    resource_id = dynamic_storage.dynamic_resource_id_for(share)

    with pytest.raises(RuntimeError, match="registration failed"):
        await subject.acquire(share, owner_id="task-1")

    primary = await store.get_temp_resource(resource_id)
    due = await store.list_due_temp_resources(datetime.now(UTC) + timedelta(seconds=1), limit=10)
    assert primary.cleanup_status == "done"
    assert len(due) == 1
    orphan = due[0]
    assert orphan.resource_id.startswith(f"{resource_id}:orphan:")
    assert orphan.resource_id != resource_id
    assert orphan.cleanup_status == "failed"
    assert orphan.file_id == "upstream-1"
    assert "secret" not in (orphan.last_error or "")
    assert adapter.deleted == ["upstream-1"]


async def test_dynamic_compensation_abandon_failure_preserves_registration_error() -> None:
    class FailingStore(AsyncInMemoryNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("registration failed")

        async def abandon_temp_resource_creation(self, *args, **kwargs):
            raise RuntimeError("Cookie=secret")

    adapter = FakeAdapter()
    subject = build_manager(store=FailingStore(), adapter=adapter)

    with pytest.raises(RuntimeError, match="registration failed") as exc_info:
        await subject.acquire(detected(), owner_id="task-1")

    notes = getattr(exc_info.value, "__notes__", ())
    assert notes == ["reservation abandon failed: RuntimeError"]
    assert "secret" not in repr(notes)
    assert adapter.deleted == ["upstream-1"]


async def test_dynamic_manager_renew_keeps_expired_resource_from_cleanup() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    subject = build_manager(store=store, adapter=adapter, ttl_seconds=60)
    acquired = await subject.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)

    await subject.renew(expired.resource_id, "task-1", expired.lifecycle_version)
    due = await store.list_due_temp_resources(datetime.now(UTC), limit=10)

    assert due == ()
