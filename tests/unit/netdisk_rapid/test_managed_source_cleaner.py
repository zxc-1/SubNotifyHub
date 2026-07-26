from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.models import SourceDisposition, TemporaryResourceRecord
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


def resolved(resource_id: str | None, *, release=None):
    return source_module().ResolvedOpenListSource(
        source=None,
        range_reader=None,
        disposition=(SourceDisposition.TEMPORARY_READONLY_MOUNT if resource_id else SourceDisposition.PERSISTENT_PATH),
        resource_id=resource_id,
        release=release,
    )


async def managed_store():
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    await store.upsert_temp_resource(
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
    await store.acquire_temp_resource("resource-1", "task-1", expires_at)
    await store.acquire_temp_resource("resource-1", "task-2", expires_at)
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


async def test_cleanup_calls_release_and_records_failure_without_raising() -> None:
    store = await managed_store()
    await store.release_temp_resource_owner("resource-1", "task-2")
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
