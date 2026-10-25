from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TemporaryResourceRecord
from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


async def claimed_resource(store, phase):
    resource = TemporaryResourceRecord(
        resource_id="native-cloud189-saved:recorded",
        resource_type="provider_saved_share",
        provider="cloud189",
        mount_path=None,
        file_id="copied-file",
        source_identity="cloud189:share:original",
        expires_at=datetime.now(UTC),
        cleanup_status="pending",
        lifecycle_version=1,
        account_id="account",
        credential_revision=1,
        provider_state={
            "phase": "verified",
            "delete_phase": phase,
            "principal": "A" * 32,
            "parent_id": "test-parent",
            "folder_id": "recorded-folder",
            "folder_name": "isolated-folder",
            "source_file_id": "original-file",
            "copy_file_id": "copied-file",
            "name": "photo.heic",
            "size": 4,
        },
    )
    await store.upsert_temp_resource(resource)
    claimed = await store.claim_temp_resource_cleanup(resource.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
    assert claimed is not None
    return claimed


def credential():
    return CredentialPayload({"session_key": "synthetic-key", "session_secret": "synthetic-secret", "temp_dir_id": "test-parent"})


@pytest.mark.parametrize("phase", ["file_requested", "folder_requested"])
@pytest.mark.parametrize("persistent", [False, True])
async def test_confirmed_cloud189_deletion_recovers_without_repeating_that_delete(phase, persistent, tmp_path):
    requests = []

    def handle(request):
        requests.append(request)
        path = request.url.path
        if path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "uMd5": "A" * 32})
        if path == "/getFileInfo.action":
            assert request.url.params["fileId"] == "copied-file"
            return httpx.Response(400, json={"res_code": "FileNotFound"})
        if path == "/listFiles.action":
            assert request.url.params["folderId"] == "recorded-folder"
            if phase == "folder_requested":
                return httpx.Response(400, json={"res_code": "FileNotFound"})
            return httpx.Response(200, json={"res_code": 0, "fileListAO": {"fileList": [], "folderList": [], "count": 0}})
        if path == "/batch/createBatchTask.action":
            assert b"recorded-folder" in request.content and b"copied-file" not in request.content
            return httpx.Response(200, json={"res_code": 0, "taskId": "folder-delete-job"})
        if path == "/batch/checkBatchTask.action":
            return httpx.Response(200, json={"res_code": 0, "taskStatus": 4})
        raise AssertionError(path)

    store = AsyncInMemoryNetdiskRapidStore()
    if persistent:
        from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

        store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    resource = await claimed_resource(store, phase)
    if persistent:
        store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
        resource = await store.get_temp_resource(resource.resource_id)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        provider = Cloud189NativeSourceProvider(http_client=http, store=store)
        await provider.delete_temp_resource(resource, credential())
    current = await store.get_temp_resource(resource.resource_id)
    assert current.provider_state["delete_phase"] == "folder_deleted"
    assert sum(r.url.path == "/batch/createBatchTask.action" for r in requests) == (1 if phase == "file_requested" else 0)


@pytest.mark.parametrize("phase", ["file_requested", "folder_requested"])
@pytest.mark.parametrize("response_type", ["still-present", "auth-failed", "invalid-receipt"])
@pytest.mark.parametrize("persistent", [False, True])
async def test_uncertain_cloud189_delete_keeps_intent_and_never_reissues(phase, response_type, persistent, tmp_path):
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/getUserInfo.action":
            return httpx.Response(200, json={"res_code": 0, "uMd5": "A" * 32})
        assert request.method == "GET"
        if response_type == "auth-failed":
            return httpx.Response(403, json={"res_code": "InvalidSessionKey"})
        if response_type == "invalid-receipt":
            return httpx.Response(200, json={"res_code": 0})
        if phase == "file_requested":
            return httpx.Response(200, json={"res_code": 0, "id": "copied-file"})
        return httpx.Response(200, json={"res_code": 0, "fileListAO": {"fileList": [], "folderList": [], "count": 0}})

    store = AsyncInMemoryNetdiskRapidStore()
    if persistent:
        from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

        store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    resource = await claimed_resource(store, phase)
    if persistent:
        store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
        resource = await store.get_temp_resource(resource.resource_id)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        provider = Cloud189NativeSourceProvider(http_client=http, store=store)
        with pytest.raises(NetdiskRapidError):
            await provider.delete_temp_resource(resource, credential())
    current = await store.get_temp_resource(resource.resource_id)
    assert current.provider_state["delete_phase"] == phase
    assert all(request.method == "GET" for request in requests)
