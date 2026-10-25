from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.native.providers.aliyun_saved_share import AliyunSavedShareProvider
from services.netdisk_rapid.native.providers.aliyun_saved_wire import AliyunSavedFileWire
from services.netdisk_rapid.native.providers.aliyun_wire import AliyunWireClient

pytestmark = pytest.mark.asyncio


async def test_aliyun_staging_verifies_identity_from_existing_access_credential():
    credential = CredentialPayload({"access_token": "synthetic"})

    class Client(AliyunSavedFileWire):
        async def _saved_request(self, *args, **kwargs):
            return {"user_id": "actual-user", "resource_drive_id": "actual-drive"}

    drive, user = await Client().own_drive(credential)
    assert (drive, user) == ("actual-drive", "actual-user")


async def test_aliyun_verified_saved_hash_is_reused_when_share_hash_is_missing():
    checkpoints = []
    initial = SimpleNamespace(provider_state={"phase": "copy_requested", "principal": "user", "name": "a.bin", "size": 3}, file_id="saved")

    class Provider(AliyunSavedShareProvider):
        async def _checkpoint(self, record, owner_id, phase, *, file_id=None, **changes):
            checkpoints.append(phase)
            return SimpleNamespace(provider_state={**record.provider_state, **changes, "phase": phase}, file_id=file_id)

    class Client:
        async def verify_saved_copy(self, *args):
            return True

        async def get_saved_file(self, *args, **kwargs):
            return {"file_id": "saved", "content_hash": "A" * 40}

    record = await Provider(client=Client())._advance_saved_copy(initial, "task", CredentialPayload({}, "user"), None, Client())
    assert record.provider_state["sha1"] == "A" * 40
    assert checkpoints == ["copied"]


async def test_aliyun_share_token_expiry_retries_once_using_same_page():
    calls = []
    responses = [
        {"share_token": "expired"},
        {"code": "ShareLinkTokenInvalid"},
        {"share_token": "fresh"},
        {"items": [], "next_marker": ""},
    ]

    async def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=200, json=lambda: responses.pop(0))

    client = AliyunWireClient(SimpleNamespace(post=post))
    result = await client.list_share(
        share_id="share", parent_ref="root", password=None, credential=CredentialPayload({"access_token": "synthetic"}), cursor="page-two"
    )
    assert result["items"] == []
    pages = [kwargs for url, kwargs in calls if url == client.list_url]
    assert len(pages) == 2 and all(page["json"]["marker"] == "page-two" for page in pages)
    assert [page["headers"]["x-share-token"] for page in pages] == ["expired", "fresh"]


async def test_aliyun_concurrent_share_lists_follow_upstream_rate_limit():
    import asyncio
    import time

    calls = []

    async def post(url, **kwargs):
        if url.endswith("get_share_token"):
            payload = {"share_token": "synthetic-share"}
        else:
            calls.append(time.monotonic())
            payload = {"items": [], "next_marker": ""}
        return SimpleNamespace(status_code=200, json=lambda: payload)

    client = AliyunWireClient(SimpleNamespace(post=post))
    material = CredentialPayload({"access_token": "synthetic"})
    await asyncio.gather(*(client.list_share(share_id="share", parent_ref="root", password=None, credential=material) for _ in range(3)))

    assert len(calls) == 3
    assert all(right - left >= 1 / 3.9 - 0.01 for left, right in zip(calls, calls[1:], strict=False))


async def test_aliyun_rate_limited_listing_retries_only_same_read_page(monkeypatch):
    from unittest.mock import AsyncMock

    calls = []
    statuses = [429, 200]

    async def post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("get_share_token"):
            return SimpleNamespace(status_code=200, json=lambda: {"share_token": "synthetic-share"})
        return SimpleNamespace(status_code=statuses.pop(0), json=lambda: {"items": [], "next_marker": ""})

    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    client = AliyunWireClient(SimpleNamespace(post=post))
    result = await client.list_share(
        share_id="share", parent_ref="recorded-folder", password=None, credential=CredentialPayload({"access_token": "synthetic"}), cursor="page-two"
    )

    assert result["items"] == []
    pages = [kwargs for url, kwargs in calls if url == client.list_url]
    assert len(pages) == 2
    assert pages[0]["json"] == pages[1]["json"]
    assert pages[1]["json"]["parent_file_id"] == "recorded-folder"
    assert pages[1]["json"]["marker"] == "page-two"


async def test_aliyun_persistent_list_limit_is_bounded_and_download_is_not_replayed(monkeypatch):
    from unittest.mock import AsyncMock

    from services.netdisk_rapid.errors import NetdiskRapidError

    calls = []

    async def post(url, **kwargs):
        calls.append(url)
        if url.endswith("get_share_token"):
            return SimpleNamespace(status_code=200, json=lambda: {"share_token": "synthetic-share"})
        return SimpleNamespace(status_code=429, json=lambda: {})

    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    material = CredentialPayload({"access_token": "synthetic"})
    client = AliyunWireClient(SimpleNamespace(post=post))
    with pytest.raises(NetdiskRapidError) as error:
        await client.list_share(share_id="share", parent_ref="root", password=None, credential=material)
    assert error.value.code == "NATIVE_PROVIDER_RATE_LIMITED"
    assert calls.count(client.list_url) == 3
    calls.clear()
    with pytest.raises(NetdiskRapidError) as error:
        await client.get_download_url(source={"share_id": "share", "id": "source", "drive_id": "drive"}, password=None, credential=material)
    assert error.value.code == "NATIVE_PROVIDER_RATE_LIMITED"
    assert calls.count(client.download_url) == 1


async def test_aliyun_sweeper_reverifies_configured_credential_without_bound_principal():
    from datetime import UTC, datetime, timedelta

    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.native.registry import NativeProviderRegistry
    from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService
    from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
    from tests.unit.netdisk_rapid.aliyun_saved_fixture import AliyunSavedUpstream, task

    store = AsyncInMemoryNetdiskRapidStore()
    upstream = AliyunSavedUpstream(store)
    raw = CredentialPayload({"access_token": "synthetic-access"})
    provider = AliyunNativeSourceProvider(http_client=upstream.http, store=store)
    try:
        source = await provider.resolve(task(), raw, None)
        await store.release_temp_resource_owner(source.temp_resource.resource_id, "aliyun-task", source.temp_resource.lifecycle_version)
        from contextlib import asynccontextmanager

        class Resolver:
            async def get_account(self, account_id):
                return SimpleNamespace(provider_id="aliyun", credential_revision=2)

            @asynccontextmanager
            async def lease(self, account_id):
                yield raw

        sweeper = NativeTempResourceCleanupService(
            store=store, provider_registry=NativeProviderRegistry((provider,)), credential_resolver=Resolver(), batch_size=1
        )
        assert await sweeper.run_once(datetime.now(UTC) + timedelta(hours=2)) == 1
        assert upstream.trashed == ["copied-file"]
        assert upstream.deleted_folders == [upstream.folder["file_id"]]
        assert (await store.get_temp_resource(source.temp_resource.resource_id)).cleanup_status == "done"
    finally:
        await upstream.http.aclose()


async def test_aliyun_lost_empty_folder_delete_receipt_is_reconciled_without_repeating_write():
    from datetime import UTC, datetime, timedelta

    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
    from tests.unit.netdisk_rapid.aliyun_saved_fixture import AliyunSavedUpstream, credential, task

    store = AsyncInMemoryNetdiskRapidStore()
    upstream = AliyunSavedUpstream(store)
    provider = AliyunNativeSourceProvider(http_client=upstream.http, store=store)
    try:
        source = await provider.resolve(task(), credential(), None)
        upstream.fault = "folder_trash_response_lost"
        with pytest.raises(NetdiskRapidError):
            await provider.cleanup(source.temp_resource, credential(), None)
        resource = await store.get_temp_resource(source.temp_resource.resource_id)
        assert resource.provider_state["cleanup_folder_phase"] == "requested"
        claimed = await store.claim_temp_resource_cleanup(resource.resource_id, datetime.now(UTC), datetime.now(UTC) + timedelta(minutes=5))
        upstream.fault = None
        await provider.delete_temp_resource(claimed, credential())
        assert upstream.deleted_folders == [upstream.folder["file_id"]]
        assert (await store.get_temp_resource(resource.resource_id)).provider_state["cleanup_folder_phase"] == "deleted"
    finally:
        await upstream.http.aclose()


@pytest.mark.parametrize("removed", [True, False])
async def test_async_folder_recycle_requires_confirmed_remote_absence(removed):
    import httpx

    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
    from tests.unit.netdisk_rapid.aliyun_saved_fixture import AliyunSavedUpstream, credential, task

    store = AsyncInMemoryNetdiskRapidStore()
    upstream = AliyunSavedUpstream(store)
    provider = AliyunNativeSourceProvider(http_client=upstream.http, store=store)
    try:
        source = await provider.resolve(task(), credential(), None)
        original = upstream.respond

        async def async_trash(request):
            result = await original(request)
            if request.url.path == "/adrive/v4/batch":
                body = json.loads(request.content)
                item = body["requests"][0]
                if item["url"] == "/recyclebin/trash" and item["body"]["file_id"] == upstream.folder["file_id"]:
                    upstream.folder["trashed"] = removed
                    return upstream.batch_response(item, 202, {"file_id": upstream.folder["file_id"], "async_task_id": "recycle-job"})
            return result

        await upstream.http.aclose()
        upstream.http = httpx.AsyncClient(transport=httpx.MockTransport(async_trash))
        provider = AliyunNativeSourceProvider(http_client=upstream.http, store=store)
        if removed:
            await provider.cleanup(source.temp_resource, credential(), None)
            assert (await store.get_temp_resource(source.temp_resource.resource_id)).cleanup_status == "done"
        else:
            with pytest.raises(NetdiskRapidError) as error:
                await provider.cleanup(source.temp_resource, credential(), None)
            assert error.value.code == "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"
            current = await store.get_temp_resource(source.temp_resource.resource_id)
            assert current.provider_state["cleanup_folder_phase"] == "requested"
        assert len(upstream.deleted_folders) == 1
    finally:
        await upstream.http.aclose()
