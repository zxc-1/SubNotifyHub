from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
from services.netdisk_rapid.native.providers.managed import ManagedTemporaryShareProvider
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.unit.netdisk_rapid.aliyun_saved_fixture import AliyunSavedUpstream, credential, task

pytestmark = pytest.mark.asyncio


def provider(upstream, store):
    assert issubclass(AliyunNativeSourceProvider, ManagedTemporaryShareProvider), "Aliyun transfers must own a persisted temporary copy"
    return AliyunNativeSourceProvider(http_client=upstream.http, store=store)


@pytest_asyncio.fixture
async def runtime(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = AliyunSavedUpstream(store)
    try:
        yield upstream, store, tmp_path / "rapid.db"
    finally:
        await upstream.http.aclose()


async def test_aliyun_copies_one_file_reads_original_bytes_and_recycles_only_the_copy(runtime):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)

    assert source.temp_resource is not None
    record = await store.get_temp_resource(source.temp_resource.resource_id)
    assert record.file_id == "copied-file"
    assert record.provider_state["drive_id"] == "own-drive"
    assert record.provider_state["phase"] == "copied"
    assert record.initialization_pending is False
    content = await adapter.refresh_content(source, credential(), None)
    assert await content.read_range(0, 4) == b"data"
    await adapter.cleanup(source.temp_resource, credential(), None)
    await adapter.cleanup(source.temp_resource, credential(), None)

    assert upstream.mkdir_calls == upstream.copy_calls == 1
    assert upstream.trashed == ["copied-file"]
    assert upstream.folder is not None
    assert (await store.get_temp_resource(record.resource_id)).cleanup_status == "done"
    assert not any(path == "/v2/file/get_share_link_download_url" for path, _ in upstream.calls)


@pytest.mark.parametrize("fault", ["copy_timeout", "copy_cancel"])
async def test_lost_copy_response_resumes_after_sqlite_reopen_without_another_copy(runtime, fault):
    upstream, store, path = runtime
    adapter = provider(upstream, store)
    upstream.fault = fault
    with pytest.raises((NetdiskRapidError, asyncio.CancelledError)):
        await adapter.resolve(task(), credential(), None)
    record = await upstream.progress()
    assert record.provider_state["phase"] == "copy_requested"
    assert record.cleanup_status == "pending"

    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    upstream.fault = None
    adapter = provider(upstream, reopened)
    source = await adapter.resolve(task(), credential(), None)
    assert source.temp_resource.resource_id == record.resource_id
    assert source.temp_resource.lifecycle_version == record.lifecycle_version
    await adapter.cleanup(source.temp_resource, credential(), None)
    assert upstream.mkdir_calls == upstream.copy_calls == 1
    assert upstream.trashed == ["copied-file"]


@pytest.mark.parametrize("fault", ["mkdir_timeout", "mkdir_exists", "copy_timeout_no_file"])
async def test_unknown_write_outcome_never_replays_or_guesses_a_cleanup_target(runtime, fault):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    upstream.fault = fault
    with pytest.raises(NetdiskRapidError):
        await adapter.resolve(task(), credential(), None)
    counts = (upstream.mkdir_calls, upstream.copy_calls)
    upstream.fault = None
    with pytest.raises(NetdiskRapidError) as failure:
        await adapter.resolve(task(), credential(), None)
    assert failure.value.code == "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"
    assert (upstream.mkdir_calls, upstream.copy_calls) == counts
    assert upstream.trashed == []


async def test_async_copy_is_polled_and_not_submitted_again(runtime):
    upstream, store, _ = runtime
    upstream.copy_async = True
    source = await provider(upstream, store).resolve(task(), credential(), None)
    assert source.temp_resource is not None
    assert upstream.async_polls == 1
    assert upstream.copy_calls == 1


async def test_async_copy_running_then_succeed_completes_within_bounded_polling(runtime):
    upstream, store, _ = runtime
    upstream.copy_async = True
    upstream.async_states = ["Running", "Running", "Succeed"]
    source = await provider(upstream, store).resolve(task(), credential(), None)
    assert source.temp_resource is not None
    assert upstream.copy_calls == 1
    assert upstream.async_polls == 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("drive_id", "foreign-drive"),
        ("parent_file_id", "other-folder"),
        ("file_id", "source-file"),
        ("name", "different.heic"),
        ("size", 5),
        ("type", "folder"),
    ],
)
async def test_download_and_cleanup_refuse_a_file_whose_ownership_or_metadata_changed(runtime, field, value):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)
    upstream.saved[field] = value
    with pytest.raises(NetdiskRapidError):
        await adapter.refresh_content(source, credential(), None)
    with pytest.raises(NetdiskRapidError):
        await adapter.cleanup(source.temp_resource, credential(), None)
    assert upstream.trashed == []
    assert not any(path == "/v2/file/get_download_url" for path, _ in upstream.calls)
    assert (await store.get_temp_resource(source.temp_resource.resource_id)).cleanup_status == "failed"


async def test_cleanup_uses_saved_access_and_never_refreshes_after_restart(runtime):
    upstream, store, _ = runtime
    source = await provider(upstream, store).resolve(task(), credential(), None)
    rotated = CredentialPayload(values={"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}, principal_key="user-a")
    await provider(upstream, store).cleanup(source.temp_resource, rotated, None)
    assert upstream.refresh_calls == 0
    assert upstream.trashed == ["copied-file"]


async def test_cleanup_rejects_another_principal_before_remote_mutation(runtime):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)
    with pytest.raises(NetdiskRapidError):
        await adapter.cleanup(source.temp_resource, replace(credential(), principal_key="user-b"), None)
    assert upstream.trashed == []


async def test_missing_access_token_keeps_cleanup_pending_without_refresh(runtime):
    upstream, store, _ = runtime
    source = await provider(upstream, store).resolve(task(), credential(), None)
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).cleanup(
            source.temp_resource, CredentialPayload(values={"refresh_token": "synthetic-refresh"}, principal_key="user-a"), None
        )
    assert upstream.refresh_calls == 0
    assert upstream.trashed == []


async def test_reopen_with_owned_snapshot_does_not_copy_again(runtime):
    upstream, store, path = runtime
    source = await provider(upstream, store).resolve(task(), credential(), None)
    ref = source.temp_resource
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    resumed = await provider(upstream, reopened).resolve(
        task(source_temp_resource_id=ref.resource_id, source_temp_resource_version=ref.lifecycle_version), credential(), None
    )
    assert resumed.temp_resource == ref
    assert upstream.copy_calls == 1


async def test_snapshot_cannot_be_taken_over_by_a_different_task(runtime):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)
    ref = source.temp_resource
    with pytest.raises(NetdiskRapidError):
        await adapter.resolve(
            task(task_id="other-task", source_temp_resource_id=ref.resource_id, source_temp_resource_version=ref.lifecycle_version), credential(), None
        )
    assert upstream.copy_calls == 1


async def test_sweeper_can_recover_a_confirmed_copy_after_cancel_without_refresh(runtime):
    upstream, store, path = runtime
    upstream.fault = "copy_cancel"
    with pytest.raises(asyncio.CancelledError):
        await provider(upstream, store).resolve(task(), credential(), None)
    record = await upstream.progress()
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    claimed = await reopened.claim_temp_resource_cleanup(record.resource_id, datetime.now(UTC) + timedelta(hours=2), datetime.now(UTC) + timedelta(hours=3))
    assert claimed is not None
    upstream.fault = None
    await provider(upstream, reopened).delete_temp_resource(claimed, credential())
    assert upstream.trashed == ["copied-file"]
    assert upstream.refresh_calls == 0


@pytest.mark.parametrize(
    "url",
    [
        "https://cn-beijing-data.aliyundrive.net/photo?x-oss-process=image/resize,w_160/format,jpg",
        "https://cn-beijing-data.aliyundrive.net.attacker.invalid/photo",
    ],
)
async def test_saved_download_rejects_transformed_content_and_untrusted_hosts(runtime, url):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)
    upstream.download = url
    with pytest.raises(NetdiskRapidError):
        await adapter.refresh_content(source, credential(), None)


async def test_lost_copy_with_unrelated_extra_file_is_not_automatically_adopted(runtime):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    upstream.fault = "copy_timeout"
    with pytest.raises(NetdiskRapidError):
        await adapter.resolve(task(), credential(), None)
    upstream.extra = [{**upstream.saved, "file_id": "unrelated", "name": "unrelated.heic"}]
    with pytest.raises(NetdiskRapidError):
        await adapter.resolve(task(), credential(), None)
    assert upstream.copy_calls == 1
    assert upstream.trashed == []


async def test_saved_copy_can_resume_when_original_share_expired(runtime):
    upstream, store, path = runtime
    first = await provider(upstream, store).resolve(task(), credential(), None)
    upstream.fault = "share_expired"
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    adapter = provider(upstream, reopened)
    resumed = await adapter.resolve(task(), credential(), None)
    assert resumed.temp_resource == first.temp_resource
    assert await (await adapter.refresh_content(resumed, credential(), None)).read_range(0, 4) == b"data"
    assert upstream.copy_calls == 1


async def test_new_lifecycle_retains_previous_completed_copy_audit(runtime):
    upstream, store, path = runtime
    adapter = provider(upstream, store)
    first = await adapter.resolve(task(), credential(), None)
    await adapter.cleanup(first.temp_resource, credential(), None)
    old = await store.get_temp_resource(first.temp_resource.resource_id)
    second = await adapter.resolve(task(), credential(), None)
    assert second.temp_resource.lifecycle_version == first.temp_resource.lifecycle_version + 1
    history = await PersistentNetdiskRapidStore(path).get_temp_resource(f"{old.resource_id}:history:{old.lifecycle_version}")
    assert history.cleanup_status == "skipped"
    assert history.file_id == "copied-file"
    assert history.provider_state == old.provider_state
    assert history.provider_state["folder_id"] != (await store.get_temp_resource(old.resource_id)).provider_state["folder_id"]


async def test_cleanup_rejects_expired_claim_before_deleting(runtime):
    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)
    ref = source.temp_resource
    claimed = await store.release_and_claim_temp_resource_cleanup(
        ref.resource_id, task().task_id, datetime.now(UTC), datetime.now(UTC) - timedelta(seconds=1), ref.lifecycle_version
    )
    assert claimed is not None
    with pytest.raises(NetdiskRapidError):
        await adapter.delete_temp_resource(claimed, credential())
    assert upstream.trashed == []


async def test_recovery_checkpoint_precedes_recycle_so_lost_recycle_response_is_idempotent(runtime):
    upstream, store, path = runtime
    upstream.fault = "copy_timeout"
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).resolve(task(), credential(), None)
    record = await upstream.progress()
    claimed = await store.claim_temp_resource_cleanup(record.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
    upstream.fault = "trash_response_lost"
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).delete_temp_resource(claimed, credential())
    recorded = await store.get_temp_resource(record.resource_id)
    assert recorded.file_id == "copied-file", "cleanup must persist the reconciled file before recycling"
    await store.mark_temp_cleanup_failed(record.resource_id, claimed.cleanup_claim_token, "synthetic failed response")
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    retry = await reopened.claim_temp_resource_cleanup(record.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
    upstream.fault = None
    await provider(upstream, reopened).delete_temp_resource(retry, credential())
    assert upstream.trashed == ["copied-file"]


async def test_immediate_cleanup_handles_confirmed_empty_folder_without_a_file_id(runtime):
    from services.netdisk_rapid.native.content import NativeTempResource

    upstream, store, _ = runtime
    adapter = provider(upstream, store)
    original = upstream.respond

    async def fail_first_folder_read(request):
        if request.url.path == "/v2/file/get":
            upstream.fault = "folder_read_timeout"
        return await original(request)

    import httpx

    await upstream.http.aclose()
    upstream.http = httpx.AsyncClient(transport=httpx.MockTransport(fail_first_folder_read))
    adapter = provider(upstream, store)
    with pytest.raises(NetdiskRapidError):
        await adapter.resolve(task(), credential(), None)
    record = await upstream.progress()
    assert record.provider_state["phase"] == "folder_ready"
    upstream.fault = None
    await upstream.http.aclose()
    upstream.http = httpx.AsyncClient(transport=httpx.MockTransport(original))
    adapter = provider(upstream, store)
    ref = NativeTempResource(record.resource_id, "aliyun_saved_share", record.lifecycle_version, task().task_id)
    await adapter.cleanup(ref, credential(), None)
    assert (await store.get_temp_resource(record.resource_id)).cleanup_status == "done"
    assert upstream.copy_calls == 0
    assert upstream.trashed == []


@pytest.mark.parametrize("failure", ["exception", "stale"])
async def test_cleanup_completion_failure_is_reported_and_preserves_audit(runtime, monkeypatch, failure):
    upstream, store, path = runtime
    adapter = provider(upstream, store)
    source = await adapter.resolve(task(), credential(), None)

    async def fail_marker(*args):
        if failure == "exception":
            raise OSError("synthetic completion persistence failure")
        return None

    monkeypatch.setattr(store, "mark_temp_cleanup_done", fail_marker)
    with pytest.raises((OSError, NetdiskRapidError)):
        await adapter.cleanup(source.temp_resource, credential(), None)
    assert upstream.trashed == ["copied-file"]
    record = await PersistentNetdiskRapidStore(path).get_temp_resource(source.temp_resource.resource_id)
    assert record.cleanup_status == "cleaning"
    evidence = [row for key, row in store._temp_resources.items() if ":orphan:" in key]
    assert len(evidence) == 1
    assert evidence[0].cleanup_status == "skipped"
    assert evidence[0].file_id == "copied-file"


async def test_cleanup_revalidates_claim_after_metadata_reads_before_recycling(runtime):
    import httpx

    upstream, store, _ = runtime
    source = await provider(upstream, store).resolve(task(), credential(), None)
    ref = source.temp_resource
    claimed = await store.release_and_claim_temp_resource_cleanup(
        ref.resource_id, task().task_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5), ref.lifecycle_version
    )
    original = upstream.respond
    reclaimed = False

    async def lose_claim_during_read(request):
        nonlocal reclaimed
        response = await original(request)
        if request.url.path == "/v2/file/get" and not reclaimed:
            await store.mark_temp_cleanup_failed(ref.resource_id, claimed.cleanup_claim_token, "synthetic old worker stalled")
            await store.claim_temp_resource_cleanup(ref.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
            reclaimed = True
        return response

    await upstream.http.aclose()
    upstream.http = httpx.AsyncClient(transport=httpx.MockTransport(lose_claim_during_read))
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).delete_temp_resource(claimed, credential())
    assert reclaimed
    assert upstream.trashed == []


async def test_cleanup_waits_for_pending_async_copy_and_never_reissues_it(runtime):
    upstream, store, _ = runtime
    upstream.copy_async = True
    upstream.async_state = "Running"
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).resolve(task(), credential(), None)
    record = await upstream.progress()
    claimed = await store.claim_temp_resource_cleanup(record.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, store).delete_temp_resource(claimed, credential())
    assert upstream.trashed == []
    assert upstream.copy_calls == 1
    assert (await store.get_temp_resource(record.resource_id)).provider_state["async_task_id"] == "copy-job"
    upstream.async_state = "Succeed"
    await provider(upstream, store).delete_temp_resource(claimed, credential())
    assert upstream.trashed == ["copied-file"]


async def test_staging_requires_cleanup_checkpoint_before_any_cloud_write(runtime, monkeypatch):
    upstream, store, _ = runtime
    monkeypatch.setattr(store, "checkpoint_temp_resource_cleanup", None)
    with pytest.raises(NetdiskRapidError) as failure:
        await provider(upstream, store).resolve(task(), credential(), None)
    assert failure.value.code == "NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE"
    assert upstream.mkdir_calls == upstream.copy_calls == 0


async def test_expired_creation_without_committed_intent_can_resume_after_restart(runtime, monkeypatch):
    upstream, store, path = runtime
    reserve = store.reserve_temp_resource_creation

    async def expired_reservation(record, now, claim_expires_at, claim_token):
        return await reserve(record, now, now - timedelta(seconds=1), claim_token)

    async def crash_before_commit(*args):
        raise OSError("synthetic process stop before creation commit")

    monkeypatch.setattr(store, "reserve_temp_resource_creation", expired_reservation)
    monkeypatch.setattr(store, "commit_temp_resource_creation", crash_before_commit)
    with pytest.raises(OSError):
        await provider(upstream, store).resolve(task(), credential(), None)
    record = await upstream.progress()
    assert record.cleanup_status == "creating"
    assert upstream.mkdir_calls == upstream.copy_calls == 0
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    source = await provider(upstream, reopened).resolve(task(), credential(), None)
    assert source.temp_resource.lifecycle_version > record.lifecycle_version
    assert upstream.mkdir_calls == upstream.copy_calls == 1


async def test_active_creation_is_not_reclaimed_before_its_worker_finishes(runtime, monkeypatch):
    upstream, store, path = runtime

    async def crash_before_commit(*args):
        raise OSError("synthetic process stop before creation commit")

    monkeypatch.setattr(store, "commit_temp_resource_creation", crash_before_commit)
    with pytest.raises(OSError):
        await provider(upstream, store).resolve(task(), credential(), None)
    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    with pytest.raises(NetdiskRapidError):
        await provider(upstream, reopened).resolve(task(), credential(), None)
    assert upstream.mkdir_calls == upstream.copy_calls == 0


async def test_cleanup_of_missing_copy_is_idempotent_even_when_its_folder_is_missing(runtime):
    import httpx

    upstream, store, _ = runtime
    source = await provider(upstream, store).resolve(task(), credential(), None)
    original = upstream.respond

    async def deleted_folder_and_copy(request):
        if request.url.path == "/v2/file/get":
            return httpx.Response(404, json={"code": "NotFound.FileId"})
        return await original(request)

    await upstream.http.aclose()
    upstream.http = httpx.AsyncClient(transport=httpx.MockTransport(deleted_folder_and_copy))
    await provider(upstream, store).cleanup(source.temp_resource, credential(), None)
    assert upstream.trashed == []
    assert (await store.get_temp_resource(source.temp_resource.resource_id)).cleanup_status == "done"
