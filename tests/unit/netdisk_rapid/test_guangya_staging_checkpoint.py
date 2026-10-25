"""A lost Guangya staging receipt cannot authorize another copy after restart."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from services.netdisk_rapid.native.providers.guangya import GuangyaNativeSourceProvider
from services.netdisk_rapid.native.providers.managed import ManagedTemporaryShareProvider
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from tests.unit.netdisk_rapid.test_guangya_self_share import COPY, CREDENTIAL, RESTORE, GuangyaScenario
from tests.unit.netdisk_rapid.test_managed_native_share_provider import _task
from tests.unit.netdisk_rapid.test_native_temp_cleanup import _CredentialResolver

pytestmark = pytest.mark.asyncio


def task():
    return replace(_task(), provider="guangya_share", source_identity="guangya:share-1:source-1")


async def resource(store, queued):
    provider = GuangyaNativeSourceProvider(store=store)
    locator = provider._task_locator(queued)
    expected = provider._new_temp_resource(queued, locator, queued.source_identity, 4)
    return await store.get_temp_resource(expected.resource_id)


async def test_copy_checkpoint_is_durable_before_mutation_and_only_verified_copy_is_cleaned(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    observed = []

    async def respond(request):
        if request.url.path == COPY:
            checkpoint = await resource(PersistentNetdiskRapidStore(tmp_path / "rapid.db"), queued)
            observed.append(checkpoint)
            assert checkpoint.provider_state["phase"] == "copy_requested"
            assert checkpoint.initialization_pending and checkpoint.file_id is None
            assert await store.has_active_temp_resource_owner(checkpoint.resource_id, queued.task_id, datetime.now(UTC))
        return upstream.respond(request)

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
            provider = GuangyaNativeSourceProvider(http_client=client, store=store)
            source = await provider.resolve(queued, CREDENTIAL, None)
            assert len(observed) == 1
            checkpoint = await resource(store, queued)
            assert checkpoint.file_id == "new-copy" and checkpoint.provider_state["phase"] == "copied"
            assert not checkpoint.initialization_pending
            await provider.cleanup(source.temp_resource, CREDENTIAL, None)
        assert upstream.deleted == ["new-copy"]
        assert upstream.paths.count(COPY) == 1 and RESTORE not in upstream.paths
        assert (await resource(store, queued)).cleanup_status == "done"
    finally:
        await upstream.http.aclose()


async def test_copy_response_loss_keeps_unknown_checkpoint_and_restart_does_not_repeat_write(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    upstream.copy_fault = True
    try:
        provider = GuangyaNativeSourceProvider(http_client=upstream.http, store=store)
        with pytest.raises(NetdiskRapidError, match="NATIVE_PROVIDER_UNAVAILABLE"):
            await provider.resolve(queued, CREDENTIAL, None)
        checkpoint = await resource(store, queued)
        assert checkpoint.provider_state["phase"] == "copy_requested"
        assert checkpoint.initialization_pending and checkpoint.file_id is None
        assert checkpoint.cleanup_status == "pending"
        assert (await store.get_task(queued.task_id)).source_temp_resource_id is None
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"):
            await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        assert upstream.paths.count(COPY) == 1 and RESTORE not in upstream.paths and upstream.deleted == []
        assert await store.list_due_temp_resources(datetime.now(UTC) + timedelta(days=1), limit=10) == ()
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize("owner", ["synthetic-user", "another-user"])
async def test_unknown_staging_remains_blocked_when_the_original_size_changes(tmp_path, backend, owner):
    store = AsyncInMemoryNetdiskRapidStore() if backend == "memory" else PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario(owner=owner)
    mutation = COPY if owner == CREDENTIAL.principal_key else RESTORE

    def respond(request):
        response = upstream.respond(request)
        if request.url.path == mutation:
            raise httpx.ReadTimeout("synthetic staging receipt lost")
        return response

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
            with pytest.raises(NetdiskRapidError, match="NATIVE_PROVIDER_UNAVAILABLE"):
                await GuangyaNativeSourceProvider(http_client=client, store=store).resolve(queued, CREDENTIAL, None)
            previous = await resource(store, queued)
            upstream.original["fileSize"] = 5
            if backend == "sqlite":
                store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
            with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"):
                await GuangyaNativeSourceProvider(http_client=client, store=store).resolve(queued, CREDENTIAL, None)
        assert upstream.paths.count(mutation) == 1
        assert (await store.get_temp_resource(previous.resource_id)).provider_state == previous.provider_state
        assert upstream.deleted == []
        assert await store.list_due_temp_resources(datetime.now(UTC) + timedelta(days=1), limit=10) == ()
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
async def test_legacy_size_based_unknown_checkpoint_is_found_after_source_metadata_changes(tmp_path, backend):
    store = AsyncInMemoryNetdiskRapidStore() if backend == "memory" else PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    provider = GuangyaNativeSourceProvider(store=store)
    locator = provider._task_locator(queued)
    legacy = ManagedTemporaryShareProvider._new_temp_resource(provider, queued, locator, queued.source_identity, 4)
    state = {
        "version": 1,
        "phase": "copy_requested",
        "owner_id": queued.task_id,
        "share_id": locator.share_id,
        "source_file_id": locator.entry_ref,
        "size": 4,
        "operation": "copy",
        "parent_id": "temporary-dir",
    }
    now = datetime.now(UTC)
    reserved = await store.reserve_temp_resource_creation(replace(legacy, initialization_pending=True), now, now + timedelta(minutes=5), "legacy-claim")
    record, _ = await store.commit_temp_resource_creation(replace(reserved, provider_state=state), queued.task_id, now + timedelta(minutes=5), "legacy-claim")
    await store.release_temp_resource_owner(record.resource_id, queued.task_id, record.lifecycle_version)
    if backend == "sqlite":
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = GuangyaScenario()
    upstream.original["fileSize"] = 5
    upstream.saved["fileSize"] = 5
    try:
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"):
            await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        assert COPY not in upstream.paths and RESTORE not in upstream.paths
        assert (await store.get_temp_resource(record.resource_id)).provider_state == state
        assert await store.list_due_temp_resources(now + timedelta(days=1), limit=10) == ()
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
async def test_preflight_failure_then_expired_cleanup_allows_corrected_task_retry(tmp_path, backend):
    store = AsyncInMemoryNetdiskRapidStore() if backend == "memory" else PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    upstream.directory["resType"] = 1
    try:
        provider = GuangyaNativeSourceProvider(http_client=upstream.http, store=store)
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await provider.resolve(queued, CREDENTIAL, None)
        failed = await resource(store, queued)
        await store.update_task(queued.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
        cleanup = NativeTempResourceCleanupService(
            store=store,
            provider_registry=NativeProviderRegistry((provider,)),
            credential_resolver=_CredentialResolver(),
            batch_size=1,
        )
        await cleanup.run_once(datetime.now(UTC) + timedelta(days=1))
        await cleanup.run_once(datetime.now(UTC) + timedelta(days=2))
        assert await store.list_due_temp_resources(datetime.now(UTC) + timedelta(days=3), limit=10) == ()
        assert COPY not in upstream.paths and RESTORE not in upstream.paths and upstream.deleted == []
        upstream.directory["resType"] = 2
        await store.update_task(queued.task_id, TransferTaskPatch(status=TaskStatus.PENDING))
        if backend == "sqlite":
            store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
        source = await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        assert source.temp_resource.lifecycle_version == failed.lifecycle_version + 1
        assert upstream.paths.count(COPY) == 1
        history = await store.get_temp_resource(f"{failed.resource_id}:history:{failed.lifecycle_version}")
        assert history.file_id is None and history.cleanup_status == "skipped"
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize("expired", [False, True])
async def test_crash_between_reservation_and_prepared_commit_can_resume_after_claim_expiry(tmp_path, backend, expired):
    store = AsyncInMemoryNetdiskRapidStore() if backend == "memory" else PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    provider = GuangyaNativeSourceProvider(store=store)
    expected = provider._new_temp_resource(queued, provider._task_locator(queued), queued.source_identity, 4)
    now = datetime.now(UTC)
    reserved = await store.reserve_temp_resource_creation(
        replace(expected, initialization_pending=True), now, now + timedelta(minutes=-1 if expired else 5), "interrupted-claim"
    )
    if backend == "sqlite":
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = GuangyaScenario()
    try:
        provider = GuangyaNativeSourceProvider(http_client=upstream.http, store=store)
        if expired:
            source = await provider.resolve(queued, CREDENTIAL, None)
            assert source.temp_resource.lifecycle_version == reserved.lifecycle_version + 1
            assert upstream.paths.count(COPY) == 1
        else:
            with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS"):
                await provider.resolve(queued, CREDENTIAL, None)
            assert COPY not in upstream.paths and RESTORE not in upstream.paths
            assert (await store.get_temp_resource(reserved.resource_id)).creation_claim_token == "interrupted-claim"
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
async def test_expired_legacy_reservation_cannot_change_its_identity_when_metadata_changes(tmp_path, backend):
    store = AsyncInMemoryNetdiskRapidStore() if backend == "memory" else PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    provider = GuangyaNativeSourceProvider(store=store)
    locator = provider._task_locator(queued)
    legacy = ManagedTemporaryShareProvider._new_temp_resource(provider, queued, locator, queued.source_identity, 4)
    now = datetime.now(UTC)
    await store.reserve_temp_resource_creation(replace(legacy, initialization_pending=True), now, now - timedelta(minutes=1), "legacy-expired")
    if backend == "sqlite":
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = GuangyaScenario()
    upstream.original["fileSize"] = 5
    upstream.copy_fault = True
    try:
        for _ in range(2):
            with pytest.raises(NetdiskRapidError, match="NATIVE_SOURCE_METADATA_CHANGED"):
                await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        assert COPY not in upstream.paths and RESTORE not in upstream.paths
        saved = await store.get_temp_resource(legacy.resource_id)
        assert saved.source_identity == legacy.source_identity and saved.provider_state == {}
    finally:
        await upstream.http.aclose()


async def test_initialized_copy_can_resume_from_persisted_task_without_new_staging(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    try:
        source = await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        await store.update_task(
            queued.task_id,
            TransferTaskPatch(source_temp_resource_id=source.temp_resource.resource_id, source_temp_resource_version=source.temp_resource.lifecycle_version),
        )
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
        resumed = await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(await store.get_task(queued.task_id), CREDENTIAL, None)
        assert resumed.temp_resource.resource_id == source.temp_resource.resource_id
        assert upstream.paths.count(COPY) == 1
    finally:
        await upstream.http.aclose()


async def test_completed_cleanup_allows_fresh_staging_and_keeps_prior_lifecycle_history(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    try:
        provider = GuangyaNativeSourceProvider(http_client=upstream.http, store=store)
        first = await provider.resolve(queued, CREDENTIAL, None)
        await provider.cleanup(first.temp_resource, CREDENTIAL, None)
        previous = await resource(store, queued)
        assert previous.cleanup_status == "done"
        store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
        second = await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        assert second.temp_resource.lifecycle_version == first.temp_resource.lifecycle_version + 1
        assert upstream.paths.count(COPY) == 2
        history = await store.get_temp_resource(f"{previous.resource_id}:history:{previous.lifecycle_version}")
        assert history.file_id == previous.file_id and history.provider_state == previous.provider_state
        assert history.cleanup_status == "skipped"
    finally:
        await upstream.http.aclose()


async def test_wrong_copy_identity_leaves_unknown_resource_without_auto_cleanup(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    queued = task()
    await store.create_task(queued)
    upstream = GuangyaScenario()
    upstream.task_file_id = "source-1"
    try:
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await GuangyaNativeSourceProvider(http_client=upstream.http, store=store).resolve(queued, CREDENTIAL, None)
        checkpoint = await resource(store, queued)
        assert checkpoint.file_id is None and checkpoint.initialization_pending
        assert upstream.deleted == []
    finally:
        await upstream.http.aclose()
