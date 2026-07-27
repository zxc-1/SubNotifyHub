from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceDisposition,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def cleaner_module():
    try:
        return importlib.import_module("services.netdisk_rapid.managed_source_cleaner")
    except ModuleNotFoundError:
        pytest.fail("managed source cleaner module is not implemented")


def source_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_source_resolver")
    except ModuleNotFoundError:
        pytest.fail("OpenList source resolver module is not implemented")


class FakeCleanupAdapter:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.deleted = []

    async def delete_temporary_storage(self, resource) -> None:
        self.deleted.append(resource.resource_id)
        if self.error is not None:
            raise self.error


def resolved(resource_id: str | None, *, release=None, lifecycle_version: int | None = 1):
    return source_module().ResolvedOpenListSource(
        source=None,
        range_reader=None,
        disposition=(SourceDisposition.TEMPORARY_READONLY_MOUNT if resource_id else SourceDisposition.PERSISTENT_PATH),
        resource_id=resource_id,
        release=release,
        lifecycle_version=(lifecycle_version if resource_id else None),
    )


async def managed_store():
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "resource-1",
            "openlist_storage",
            "aliyun_share",
            "/share-mount",
            "storage-1",
            "source-1",
            expires_at,
            "pending",
        )
    )
    await store.acquire_temp_resource("resource-1", "task-1", expires_at, resource.lifecycle_version)
    await store.acquire_temp_resource("resource-1", "task-2", expires_at, resource.lifecycle_version)
    return store


async def test_cleanup_waits_for_the_final_owner_before_deleting_resource() -> None:
    store = await managed_store()
    adapter = FakeCleanupAdapter()
    subject = cleaner_module().ManagedSourceCleaner(store=store, cleanup_adapter=adapter)

    await subject.cleanup(resolved("resource-1"), "task-1")
    assert adapter.deleted == []
    assert await store.has_active_temp_resource_owners("resource-1", datetime.now(UTC)) is True

    await subject.cleanup(resolved("resource-1"), "task-2")
    assert adapter.deleted == ["resource-1"]
    assert (await store.get_temp_resource("resource-1")).cleanup_status == "done"


async def test_release_only_drops_current_owner_and_keeps_resource_pending() -> None:
    store = await managed_store()
    adapter = FakeCleanupAdapter()
    subject = cleaner_module().ManagedSourceCleaner(store=store, cleanup_adapter=adapter)

    await subject.release(resolved("resource-1"), "task-1")

    assert adapter.deleted == []
    assert await store.has_active_temp_resource_owner("resource-1", "task-1", datetime.now(UTC)) is False
    assert await store.has_active_temp_resource_owner("resource-1", "task-2", datetime.now(UTC)) is True
    assert (await store.get_temp_resource("resource-1")).cleanup_status == "pending"


async def test_release_only_does_not_invoke_provider_cleanup_callback() -> None:
    store = await managed_store()
    await store.release_temp_resource_owner("resource-1", "task-2", 1)
    adapter = FakeCleanupAdapter()
    callback_calls = 0

    async def provider_cleanup() -> None:
        nonlocal callback_calls
        callback_calls += 1

    subject = cleaner_module().ManagedSourceCleaner(store=store, cleanup_adapter=adapter)

    await subject.release(resolved("resource-1", release=provider_cleanup), "task-1")

    assert callback_calls == 0
    assert adapter.deleted == []
    assert await store.has_active_temp_resource_owner("resource-1", "task-1", datetime.now(UTC)) is False
    assert (await store.get_temp_resource("resource-1")).cleanup_status == "pending"


async def test_cleanup_calls_release_and_records_failure_without_raising() -> None:
    store = await managed_store()
    await store.release_temp_resource_owner("resource-1", "task-2", 1)
    release_calls = 0

    async def release() -> None:
        nonlocal release_calls
        release_calls += 1

    adapter = FakeCleanupAdapter(RuntimeError("Bearer secret-token"))
    subject = cleaner_module().ManagedSourceCleaner(store=store, cleanup_adapter=adapter)

    await subject.cleanup(resolved("resource-1", release=release), "task-1")

    resource = await store.get_temp_resource("resource-1")
    assert release_calls == 1
    assert resource.cleanup_status == "failed"
    assert resource.cleanup_attempt_count == 1
    assert "secret-token" not in (resource.last_error or "")


async def test_persistent_source_cleanup_is_a_noop() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    adapter = FakeCleanupAdapter()
    subject = cleaner_module().ManagedSourceCleaner(store=store, cleanup_adapter=adapter)

    await subject.cleanup(resolved(None), "task-1")

    assert adapter.deleted == []


@pytest.mark.parametrize("stale_outcome", ["done", "failed"])
async def test_memory_store_stale_cleanup_claim_cannot_mutate_rebuilt_resource(stale_outcome: str) -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    claimed_at = datetime.now(UTC)
    resource = TemporaryResourceRecord(
        "tmp-fenced-memory",
        "openlist_storage",
        "quark_share",
        "/mount/old",
        "old-folder",
        "quark_share:fenced",
        claimed_at - timedelta(seconds=1),
        "pending",
    )
    await store.upsert_temp_resource(resource)
    claim_a = await store.claim_temp_resource_cleanup(resource.resource_id, claimed_at, claimed_at + timedelta(minutes=1))
    claim_b = await store.claim_temp_resource_cleanup(
        resource.resource_id,
        claimed_at + timedelta(minutes=2),
        claimed_at + timedelta(minutes=3),
    )
    await store.mark_temp_cleanup_done(resource.resource_id, claim_b.cleanup_claim_token)
    rebuilt = replace(
        claim_b,
        mount_path="/mount/new",
        file_id="new-folder",
        expires_at=claimed_at + timedelta(hours=1),
        cleanup_status="pending",
        cleanup_claim_expires_at=None,
        cleanup_claim_token=None,
    )
    await store.upsert_temp_resource_and_acquire(
        rebuilt,
        "task-new",
        rebuilt.expires_at,
        claim_b.lifecycle_version,
    )

    if stale_outcome == "done":
        stale_result = await store.mark_temp_cleanup_done(resource.resource_id, claim_a.cleanup_claim_token)
    else:
        stale_result = await store.mark_temp_cleanup_failed(resource.resource_id, claim_a.cleanup_claim_token, "stale failure")

    current = await store.get_temp_resource(resource.resource_id)
    assert stale_result is None
    assert current.cleanup_status == "pending"
    assert current.file_id == "new-folder"
    assert current.lifecycle_version > claim_b.lifecycle_version
    assert await store.has_active_temp_resource_owner(resource.resource_id, "task-new", datetime.now(UTC)) is True


@pytest.mark.parametrize("stale_outcome", ["done", "failed"])
async def test_two_persistent_store_instances_fence_stale_cleanup_claim_after_rebuild(tmp_path, stale_outcome: str) -> None:
    db_path = tmp_path / f"fenced-{stale_outcome}.db"
    store_a = PersistentNetdiskRapidStore(db_path)
    store_b = PersistentNetdiskRapidStore(db_path)
    claimed_at = datetime.now(UTC)
    resource = TemporaryResourceRecord(
        "tmp-fenced-persistent",
        "provider_saved_share",
        "quark_share",
        "/mount/old",
        "old-folder",
        "quark_share:fenced",
        claimed_at - timedelta(seconds=1),
        "pending",
    )
    await store_a.upsert_temp_resource(resource)
    claim_a = await store_a.claim_temp_resource_cleanup(resource.resource_id, claimed_at, claimed_at + timedelta(minutes=1))
    claim_b = await store_b.claim_temp_resource_cleanup(
        resource.resource_id,
        claimed_at + timedelta(minutes=2),
        claimed_at + timedelta(minutes=3),
    )
    await store_b.mark_temp_cleanup_done(resource.resource_id, claim_b.cleanup_claim_token)
    rebuilt = replace(
        claim_b,
        mount_path="/mount/new",
        file_id="new-folder",
        expires_at=claimed_at + timedelta(hours=1),
        cleanup_status="pending",
        cleanup_claim_expires_at=None,
        cleanup_claim_token=None,
    )
    await store_b.upsert_temp_resource_and_acquire(
        rebuilt,
        "task-new",
        rebuilt.expires_at,
        claim_b.lifecycle_version,
    )

    if stale_outcome == "done":
        stale_result = await store_a.mark_temp_cleanup_done(resource.resource_id, claim_a.cleanup_claim_token)
    else:
        stale_result = await store_a.mark_temp_cleanup_failed(resource.resource_id, claim_a.cleanup_claim_token, "stale failure")

    reopened = PersistentNetdiskRapidStore(db_path)
    current = await reopened.get_temp_resource(resource.resource_id)
    assert stale_result is None
    assert current.cleanup_status == "pending"
    assert current.file_id == "new-folder"
    assert current.lifecycle_version > claim_b.lifecycle_version
    assert await reopened.has_active_temp_resource_owner(resource.resource_id, "task-new", datetime.now(UTC)) is True


async def test_persistent_creation_reservation_expiry_fences_stale_claimant(tmp_path) -> None:
    db_path = tmp_path / "creation-reservation-expiry.db"
    store_a = PersistentNetdiskRapidStore(db_path)
    store_b = PersistentNetdiskRapidStore(db_path)
    claimed_at = datetime.now(UTC)
    resource = TemporaryResourceRecord(
        "tmp-creation-fence",
        "openlist_storage",
        "quark_share",
        None,
        None,
        "quark_share:creation-fence",
        claimed_at + timedelta(minutes=1),
        "creating",
    )

    claim_a = await store_a.reserve_temp_resource_creation(
        resource,
        claimed_at,
        claimed_at + timedelta(minutes=1),
        "token-a",
    )
    blocked = await store_b.reserve_temp_resource_creation(
        resource,
        claimed_at + timedelta(seconds=30),
        claimed_at + timedelta(minutes=2),
        "token-b",
    )
    claim_b = await store_b.reserve_temp_resource_creation(
        resource,
        claimed_at + timedelta(minutes=2),
        claimed_at + timedelta(minutes=3),
        "token-b",
    )

    assert claim_a is not None
    assert blocked is None
    assert claim_b is not None
    assert claim_b.creation_claim_token == "token-b"
    assert claim_b.lifecycle_version > claim_a.lifecycle_version
    assert await store_a.commit_temp_resource_creation(resource, "task-a", resource.expires_at, "token-a") is None
    assert await store_a.abandon_temp_resource_creation(resource.resource_id, "token-a") is None
    current = await PersistentNetdiskRapidStore(db_path).get_temp_resource(resource.resource_id)
    assert current.cleanup_status == "creating"
    assert current.creation_claim_token == "token-b"


async def _replace_lifecycle_with_same_owner(store_a, store_b):
    now = datetime.now(UTC)
    original = TemporaryResourceRecord(
        "tmp-lifecycle-owner-fence",
        "openlist_storage",
        "quark_share",
        "/mount/a",
        "folder-a",
        "quark_share:lifecycle-fence",
        now + timedelta(minutes=1),
        "pending",
        initialization_pending=True,
    )
    lifecycle_a = await store_a.upsert_temp_resource(original)
    await store_a.acquire_temp_resource(
        original.resource_id,
        "task-same",
        original.expires_at,
        lifecycle_a.lifecycle_version,
    )
    claimed = await store_a.release_and_claim_temp_resource_cleanup(
        original.resource_id,
        "task-same",
        now,
        now + timedelta(minutes=1),
        lifecycle_a.lifecycle_version,
        require_initialization_pending=True,
    )
    await store_a.mark_temp_cleanup_done(original.resource_id, claimed.cleanup_claim_token)
    replacement = replace(
        lifecycle_a,
        mount_path="/mount/b",
        file_id="folder-b",
        expires_at=now + timedelta(hours=1),
        cleanup_status="pending",
        cleanup_claim_expires_at=None,
        cleanup_claim_token=None,
        initialization_pending=True,
    )
    lifecycle_b, owner_b = await store_b.upsert_temp_resource_and_acquire(
        replacement,
        "task-same",
        replacement.expires_at,
        lifecycle_a.lifecycle_version,
    )
    return now, lifecycle_a, lifecycle_b, owner_b


async def test_memory_store_stale_initializer_and_owner_mutations_cannot_touch_rebuilt_lifecycle() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now, lifecycle_a, lifecycle_b, owner_b = await _replace_lifecycle_with_same_owner(store, store)

    initialized = await store.mark_temp_resource_initialized(
        lifecycle_a.resource_id,
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    renewed = await store.renew_temp_resource_owner(
        lifecycle_a.resource_id,
        "task-same",
        now + timedelta(hours=2),
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    released = await store.release_temp_resource_owner(
        lifecycle_a.resource_id,
        "task-same",
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    claimed = await store.release_and_claim_temp_resource_cleanup(
        lifecycle_a.resource_id,
        "task-same",
        now,
        now + timedelta(minutes=1),
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
        require_initialization_pending=True,
    )

    current = await store.get_temp_resource(lifecycle_b.resource_id)
    assert initialized is None
    assert renewed is None
    assert released is None
    assert claimed is None
    assert current.initialization_pending is True
    assert current.cleanup_status == "pending"
    assert await store.has_active_temp_resource_owner(lifecycle_b.resource_id, "task-same", now) is True
    assert owner_b.lifecycle_version == lifecycle_b.lifecycle_version


async def test_two_persistent_stores_fence_stale_initializer_release_claim_and_owner_mutations(tmp_path) -> None:
    db_path = tmp_path / "lifecycle-owner-fence.db"
    store_a = PersistentNetdiskRapidStore(db_path)
    store_b = PersistentNetdiskRapidStore(db_path)
    now, lifecycle_a, lifecycle_b, owner_b = await _replace_lifecycle_with_same_owner(store_a, store_b)

    initialized = await store_a.mark_temp_resource_initialized(
        lifecycle_a.resource_id,
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    renewed = await store_a.renew_temp_resource_owner(
        lifecycle_a.resource_id,
        "task-same",
        now + timedelta(hours=2),
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    released = await store_a.release_temp_resource_owner(
        lifecycle_a.resource_id,
        "task-same",
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
    )
    claimed = await store_a.release_and_claim_temp_resource_cleanup(
        lifecycle_a.resource_id,
        "task-same",
        now,
        now + timedelta(minutes=1),
        expected_lifecycle_version=lifecycle_a.lifecycle_version,
        require_initialization_pending=True,
    )

    reopened = PersistentNetdiskRapidStore(db_path)
    current = await reopened.get_temp_resource(lifecycle_b.resource_id)
    assert initialized is None
    assert renewed is None
    assert released is None
    assert claimed is None
    assert current.initialization_pending is True
    assert current.cleanup_status == "pending"
    assert await reopened.has_active_temp_resource_owner(lifecycle_b.resource_id, "task-same", now) is True
    assert owner_b.lifecycle_version == lifecycle_b.lifecycle_version


async def _replace_lifecycle_with_reused_upstream_identity(store_a, store_b):
    now = datetime.now(UTC)
    lifecycle_a = await store_a.upsert_temp_resource(
        TemporaryResourceRecord(
            "tmp-upsert-acquire-fence",
            "openlist_storage",
            "quark_share",
            "/mount/A",
            "reused-folder",
            "quark_share:reused-upstream",
            now + timedelta(minutes=1),
            "pending",
        )
    )
    claimed = await store_a.claim_temp_resource_cleanup(
        lifecycle_a.resource_id,
        now,
        now + timedelta(minutes=1),
    )
    await store_a.mark_temp_cleanup_done(lifecycle_a.resource_id, claimed.cleanup_claim_token)
    lifecycle_b = await store_b.upsert_temp_resource(
        replace(
            lifecycle_a,
            mount_path="/mount/B",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
            cleanup_claim_expires_at=None,
            cleanup_claim_token=None,
        )
    )
    return now, lifecycle_a, lifecycle_b


async def test_memory_store_stale_combined_upsert_cannot_overwrite_rebuilt_lifecycle() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now, lifecycle_a, lifecycle_b = await _replace_lifecycle_with_reused_upstream_identity(store, store)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await store.upsert_temp_resource_and_acquire(
            lifecycle_a,
            "task-stale",
            now + timedelta(hours=1),
            lifecycle_a.lifecycle_version,
        )

    current = await store.get_temp_resource(lifecycle_b.resource_id)
    active = await store.has_active_temp_resource_owner(lifecycle_b.resource_id, "task-stale", now)
    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert (current.mount_path, active) == ("/mount/B", False)


async def test_two_persistent_stores_fence_stale_combined_upsert_after_rebuild(tmp_path) -> None:
    db_path = tmp_path / "upsert-acquire-fence.db"
    store_a = PersistentNetdiskRapidStore(db_path)
    store_b = PersistentNetdiskRapidStore(db_path)
    now, lifecycle_a, lifecycle_b = await _replace_lifecycle_with_reused_upstream_identity(store_a, store_b)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await store_a.upsert_temp_resource_and_acquire(
            lifecycle_a,
            "task-stale",
            now + timedelta(hours=1),
            lifecycle_a.lifecycle_version,
        )

    reopened = PersistentNetdiskRapidStore(db_path)
    current = await reopened.get_temp_resource(lifecycle_b.resource_id)
    active = await reopened.has_active_temp_resource_owner(lifecycle_b.resource_id, "task-stale", now)
    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert (current.mount_path, active) == ("/mount/B", False)


async def test_due_cleanup_ignores_active_task_bound_to_stale_lifecycle(tmp_path) -> None:
    for store in (
        AsyncInMemoryNetdiskRapidStore(),
        PersistentNetdiskRapidStore(tmp_path / "stale-task-blocker.db"),
    ):
        now = datetime.now(UTC)
        lifecycle_a = await store.upsert_temp_resource(
            TemporaryResourceRecord(
                "tmp-stale-task-blocker",
                "openlist_storage",
                "quark_share",
                "/mount",
                "folder-a",
                "source-1",
                now - timedelta(seconds=2),
                "pending",
            )
        )
        claimed = await store.claim_temp_resource_cleanup(lifecycle_a.resource_id, now, now + timedelta(minutes=1))
        await store.mark_temp_cleanup_done(lifecycle_a.resource_id, claimed.cleanup_claim_token)
        lifecycle_b = await store.upsert_temp_resource(
            replace(
                lifecycle_a,
                file_id="folder-b",
                expires_at=now - timedelta(seconds=1),
                cleanup_status="pending",
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
            )
        )
        await store.create_task(
            TransferTaskRecord(
                task_id=f"task-stale-{type(store).__name__}",
                source_type="openlist_path",
                provider="quark_share",
                source_identity="source-1",
                source_path="/mount/a.mkv",
                target_type="115_normal",
                target_cid="0",
                transfer_mode=TransferMode.REJECT,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.NONE,
                status=TaskStatus.PENDING,
                created_at=now,
                updated_at=now,
                source_temp_resource_id=lifecycle_a.resource_id,
                source_temp_resource_version=lifecycle_a.lifecycle_version,
            )
        )

        due = await store.list_due_temp_resources(now, limit=10)

        assert [item.resource_id for item in due] == [lifecycle_b.resource_id]


async def test_due_cleanup_legacy_task_none_version_blocks_only_legacy_resource_v0(tmp_path) -> None:
    for store in (
        AsyncInMemoryNetdiskRapidStore(),
        PersistentNetdiskRapidStore(tmp_path / "legacy-task-blocker.db"),
    ):
        now = datetime.now(UTC)
        legacy = TemporaryResourceRecord(
            "tmp-legacy-task-blocker",
            "openlist_storage",
            "quark_share",
            "/mount",
            "folder-legacy",
            "source-1",
            now - timedelta(seconds=1),
            "pending",
            lifecycle_version=0,
        )
        if isinstance(store, PersistentNetdiskRapidStore):
            await store._put("temp_resource", legacy.resource_id, legacy)
        else:
            store._temp_resources[legacy.resource_id] = legacy
        await store.create_task(
            TransferTaskRecord(
                task_id=f"task-legacy-{type(store).__name__}",
                source_type="openlist_path",
                provider="quark_share",
                source_identity="source-1",
                source_path="/mount/a.mkv",
                target_type="115_normal",
                target_cid="0",
                transfer_mode=TransferMode.REJECT,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.NONE,
                status=TaskStatus.PENDING,
                created_at=now,
                updated_at=now,
                source_temp_resource_id=legacy.resource_id,
                source_temp_resource_version=None,
            )
        )

        assert await store.list_due_temp_resources(now, limit=10) == ()
