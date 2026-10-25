from __future__ import annotations

import json

import httpx
import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.content import NativeTempResource
from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.unit.netdisk_rapid.aliyun_saved_fixture import AliyunSavedUpstream, credential, task

pytestmark = pytest.mark.asyncio


def minimal_receipt(upstream):
    return {"file_id": upstream.folder["file_id"], "drive_id": "own-drive", "exist": False}


@pytest.mark.parametrize("status", [200, 201])
async def test_minimal_creation_receipt_is_persisted_before_full_metadata_and_copy(tmp_path, status):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = AliyunSavedUpstream(store)
    await upstream.http.aclose()
    metadata_checks = []

    async def respond(request):
        if request.url.path == "/adrive/v2/file/createWithFolders":
            await upstream.respond(request)
            return httpx.Response(status, json=minimal_receipt(upstream))
        if request.url.path == "/v2/file/get" and json.loads(request.content)["file_id"] == upstream.folder["file_id"]:
            record = await upstream.progress()
            assert record.provider_state["folder_id"] == upstream.folder["file_id"]
            metadata_checks.append(upstream.copy_calls)
        return await upstream.respond(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = AliyunNativeSourceProvider(http_client=client, store=store)
        source = await adapter.resolve(task(), credential(), None)
        assert metadata_checks[0] == 0
        assert upstream.mkdir_calls == upstream.copy_calls == 1
        await adapter.cleanup(source.temp_resource, credential(), None)
        assert upstream.trashed == ["copied-file"]


async def test_metadata_read_failure_keeps_exact_directory_id_for_cleanup_after_restart(tmp_path):
    path = tmp_path / "rapid.db"
    store = PersistentNetdiskRapidStore(path)
    upstream = AliyunSavedUpstream(store)
    await upstream.http.aclose()

    async def respond(request):
        if request.url.path == "/adrive/v2/file/createWithFolders":
            await upstream.respond(request)
            return httpx.Response(201, json=minimal_receipt(upstream))
        if request.url.path == "/v2/file/get":
            raise httpx.ReadTimeout("synthetic metadata response lost")
        return await upstream.respond(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = AliyunNativeSourceProvider(http_client=client, store=store)
        with pytest.raises(NetdiskRapidError):
            await adapter.resolve(task(), credential(), None)
    record = await upstream.progress()
    assert record.provider_state.get("folder_id") == upstream.folder["file_id"]
    assert record.provider_state["phase"] == "folder_ready"
    assert upstream.copy_calls == 0

    reopened = PersistentNetdiskRapidStore(path)
    upstream.store = reopened
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream.respond)) as client:
        adapter = AliyunNativeSourceProvider(http_client=client, store=reopened)
        ref = NativeTempResource(record.resource_id, "aliyun_saved_share", record.lifecycle_version, task().task_id)
        await adapter.cleanup(ref, credential(), None)
    assert (await reopened.get_temp_resource(record.resource_id)).cleanup_status == "done"
    assert upstream.mkdir_calls == 1 and upstream.copy_calls == 0 and upstream.trashed == []


@pytest.mark.parametrize(
    "field,value", [("drive_id", "other-drive"), ("parent_file_id", "other-parent"), ("name", "other-name"), ("type", "file"), ("trashed", True)]
)
async def test_receipt_does_not_bypass_mismatched_full_directory_metadata(tmp_path, field, value):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = AliyunSavedUpstream(store)
    await upstream.http.aclose()
    metadata_read = False

    async def respond(request):
        nonlocal metadata_read
        if request.url.path == "/adrive/v2/file/createWithFolders":
            await upstream.respond(request)
            return httpx.Response(201, json=minimal_receipt(upstream))
        if request.url.path == "/v2/file/get":
            metadata_read = True
            return httpx.Response(200, json={**upstream.folder, field: value})
        return await upstream.respond(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = AliyunNativeSourceProvider(http_client=client, store=store)
        with pytest.raises(NetdiskRapidError) as failed:
            await adapter.resolve(task(), credential(), None)
        assert failed.value.code == "NATIVE_TEMP_RESOURCE_NOT_OWNED"
    assert metadata_read
    assert (await upstream.progress()).provider_state["folder_id"] == upstream.folder["file_id"]
    assert upstream.copy_calls == 0 and upstream.trashed == []


@pytest.mark.parametrize(
    "change",
    [{"exist": True}, {"drive_id": "other-drive"}, {"parent_file_id": "other-parent"}, {"name": "other-name"}, {"type": "file"}, {"file_id": "source-file"}],
)
async def test_explicit_conflicting_creation_receipt_is_rejected_before_followup_reads(tmp_path, change):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    upstream = AliyunSavedUpstream(store)
    await upstream.http.aclose()

    async def respond(request):
        if request.url.path == "/adrive/v2/file/createWithFolders":
            await upstream.respond(request)
            return httpx.Response(201, json={**minimal_receipt(upstream), **change})
        return await upstream.respond(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(NetdiskRapidError):
            await AliyunNativeSourceProvider(http_client=client, store=store).resolve(task(), credential(), None)
    record = await upstream.progress()
    assert record.provider_state["phase"] == "folder_requested"
    assert not record.provider_state.get("folder_id")
    assert upstream.copy_calls == 0
    assert not any(path == "/v2/file/get" for path, _ in upstream.calls)
