from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.dynamic_storage import (
    DynamicOpenListStorageManager,
    OpenListDynamicTemplate,
    OpenListDynamicTemplateRegistry,
    TempResourceCleanupService,
    validate_dynamic_provider_names,
)
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, HashBundle, SourceCapability, SourceObject, TemporaryResourceRecord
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


def detected(provider: str = "quark_share", share_id: str = "qid") -> DetectedShare:
    return DetectedShare(provider, share_id, None, f"https://example.invalid/s/{share_id}", "high")


def registry() -> OpenListDynamicTemplateRegistry:
    return OpenListDynamicTemplateRegistry([OpenListDynamicTemplate(provider="quark_share", template_id="quark", template_version="v1")])


async def test_template_registry_rejects_unknown_and_display_provider_names() -> None:
    assert validate_dynamic_provider_names(["quark_share", "uc_share"]) == ("quark_share", "uc_share")
    with pytest.raises(NetdiskRapidError) as exc:
        validate_dynamic_provider_names(["夸克网盘"])
    assert exc.value.code == "OPENLIST_DYNAMIC_PROVIDER_INVALID"

    with pytest.raises(NetdiskRapidError) as missing:
        registry().require("baidu_share")
    assert missing.value.code == "OPENLIST_FALLBACK_UNAVAILABLE"


async def test_validate_dynamic_provider_names_treats_string_input_as_single_provider() -> None:
    assert validate_dynamic_provider_names("quark_share") == ("quark_share",)


async def test_dynamic_template_rejects_nonstring_template_id_with_domain_error() -> None:
    with pytest.raises(NetdiskRapidError) as exc:
        OpenListDynamicTemplate(provider="quark_share", template_id=True, template_version="v1")

    assert exc.value.code == "OPENLIST_DYNAMIC_TEMPLATE_INVALID"


async def test_dynamic_template_rejects_nonstring_template_version_with_domain_error() -> None:
    with pytest.raises(NetdiskRapidError) as exc:
        OpenListDynamicTemplate(provider="quark_share", template_id="quark", template_version=True)

    assert exc.value.code == "OPENLIST_DYNAMIC_TEMPLATE_INVALID"


async def test_dynamic_manager_uses_deterministic_resource_id_and_creates_once_for_two_owners() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = DynamicOpenListStorageManager(
        store=store,
        adapter=adapter,
        template_registry=registry(),
        ttl_seconds=3600,
        owner_lease_seconds=10800,
    )

    first = await manager.acquire(detected(), owner_id="task-1")
    second = await manager.acquire(detected(), owner_id="task-2")

    assert first.temporary.resource_id == second.temporary.resource_id
    assert first.temporary.resource_id.startswith("openlist-dynamic:quark_share:")
    assert first.temporary.resource_id.endswith(":quark:v1")
    assert len(adapter.created) == 1
    assert first.source.path == "/tmp/qid/a.mkv"

    await manager.release(first.temporary.resource_id, "task-1")
    due = await store.list_due_temp_resources(datetime.now(UTC) + timedelta(hours=2), limit=10)
    assert due == ()


async def test_dynamic_manager_recreates_expired_storage_before_leasing() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    templates = registry()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=templates, ttl_seconds=3600)
    resource_id = templates.require("quark_share").resource_id_for(detected())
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

    acquired = await manager.acquire(detected(), owner_id="task-1")

    assert len(adapter.created) == 1
    assert acquired.temporary.file_id == "upstream-1"
    assert acquired.temporary.expires_at > datetime.now(UTC)
    assert acquired.source.path == "/tmp/qid/a.mkv"


async def test_dynamic_manager_treats_nonnumeric_ttl_as_minimum() -> None:
    manager = DynamicOpenListStorageManager(
        store=AsyncInMemoryNetdiskRapidStore(),
        adapter=FakeAdapter(),
        template_registry=registry(),
        ttl_seconds="abc",
    )

    assert manager.ttl_seconds == 60
    assert manager.owner_lease_seconds == 60


async def test_cleanup_deletes_expired_resource_without_active_owner_and_marks_404_done() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=60)
    acquired = await manager.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await manager.release(expired.resource_id, "task-1")
    adapter.delete_errors.append(NetdiskRapidError("OPENLIST_STORAGE_NOT_FOUND", "not found"))

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size=10).run_once(datetime.now(UTC))

    assert cleaned == 1
    record = await store.get_temp_resource(expired.resource_id)
    assert record.cleanup_status == "done"
    assert adapter.deleted == [expired.resource_id]


async def test_cleanup_service_treats_nonnumeric_batch_size_as_one() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=60)
    acquired = await manager.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await manager.release(expired.resource_id, "task-1")

    cleaned = await TempResourceCleanupService(store=store, adapter=adapter, batch_size="abc").run_once(datetime.now(UTC))

    assert cleaned == 1
    assert adapter.deleted == [expired.resource_id]


async def test_cleanup_failure_increments_attempts_and_redacts_error() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=60)
    acquired = await manager.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)
    await manager.release(expired.resource_id, "task-1")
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
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    lease = await manager.acquire(detected(), owner_id="task-1")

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
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    lease = await manager.acquire(detected(), owner_id="task-1")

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
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    lease = await manager.acquire(detected(), owner_id="task-1")

    assert lease.temporary.mount_path is None
    assert lease.source.path == "/"


async def test_dynamic_manager_treats_blank_upstream_resource_id_as_missing() -> None:
    class BlankResourceAdapter(FakeAdapter):
        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            created = await super().create_temporary_storage(detected)
            return replace(created, resource_id="  ")

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = BlankResourceAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    lease = await manager.acquire(detected(), owner_id="task-1")

    assert lease.temporary.file_id is None
    assert lease.temporary.resource_id.startswith("openlist-dynamic:quark_share:")


async def test_dynamic_manager_treats_nonstring_upstream_resource_id_as_missing() -> None:
    class NonStringResourceAdapter(FakeAdapter):
        async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
            created = await super().create_temporary_storage(detected)
            return replace(created, resource_id=True)

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = NonStringResourceAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    lease = await manager.acquire(detected(), owner_id="task-1")

    assert lease.temporary.file_id is None
    assert lease.temporary.resource_id.startswith("openlist-dynamic:quark_share:")


async def test_dynamic_manager_concurrent_acquire_creates_storage_once() -> None:
    import asyncio

    store = AsyncInMemoryNetdiskRapidStore()
    adapter = SlowCreateAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=3600)

    first, second = await asyncio.gather(
        manager.acquire(detected(), owner_id="task-1"),
        manager.acquire(detected(), owner_id="task-2"),
    )

    assert first.temporary.resource_id == second.temporary.resource_id
    assert len(adapter.created) == 1


async def test_dynamic_manager_renew_keeps_expired_resource_from_cleanup() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeAdapter()
    manager = DynamicOpenListStorageManager(store=store, adapter=adapter, template_registry=registry(), ttl_seconds=60)
    acquired = await manager.acquire(detected(), owner_id="task-1")
    expired = replace(acquired.temporary, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    await store.upsert_temp_resource(expired)

    await manager.renew(expired.resource_id, "task-1")
    due = await store.list_due_temp_resources(datetime.now(UTC), limit=10)

    assert due == ()
