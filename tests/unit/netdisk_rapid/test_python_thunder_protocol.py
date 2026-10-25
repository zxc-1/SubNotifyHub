from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from domain.netdisk_connections.enums import AccountStatus
from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.native.providers.baidu import BaiduNativeSourceProvider
from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider
from services.netdisk_rapid.native.providers.thunder import ThunderNativeSourceProvider
from services.netdisk_rapid.native.providers.thunder_wire import ThunderWireClient, _restored_file_id
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def task(provider):
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task",
        source_type="provider_share_entry",
        provider="189_share" if provider == "cloud189" else f"{provider}_share",
        source_identity=f"{provider}:share:source",
        source_path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_share_id="share",
        source_entry_ref="source",
        source_entry_path="/movie.mkv",
        source_account_id="account",
        source_credential_revision=1,
    )


class SavedClient:
    def __init__(self, store, provider, timeout=False):
        self.store, self.provider, self.timeout = store, provider, timeout
        self.copies = 0
        self.files = []
        self.deleted = []

    async def resolve(self, **kwargs):
        return {"id": "source", "name": "movie.mkv", "size": 4, "share_id": "share", "md5": "a" * 32}

    async def get_download_url(self, **kwargs):
        raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "no direct link")

    async def saved_context(self, credential):
        return {"principal": "official-user", "parent_id": "parent"}

    async def create_saved_folder(self, state, credential):
        assert (await self.store.list_temp_resources(provider=self.provider))[0].provider_state["phase"] == "folder_requested"
        return "isolated"

    async def list_saved_files(self, state, credential):
        return self.files

    async def copy_shared_file(self, state, password, credential):
        assert (await self.store.list_temp_resources(provider=self.provider))[0].provider_state["phase"] == "copy_requested"
        self.copies += 1
        self.files = [{"id": "saved", "parent_id": "isolated", "name": "movie.mkv", "size": 4, "md5": "a" * 32}]
        if self.timeout:
            self.timeout = False
            raise TimeoutError("request may have succeeded")
        return {"file_id": "saved"}

    async def get_saved_download_url(self, state, file_id, credential):
        assert file_id == "saved"
        return {"url": "https://download.xunlei.com/file", "headers": {}}

    async def delete_saved_file(self, state, file_id, credential):
        self.deleted.append(file_id)
        self.files = []

    async def delete_saved_folder(self, state, credential):
        assert not self.files
        self.deleted.append(state["folder_id"])


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider, ThunderNativeSourceProvider])
async def test_staging_timeout_retains_checkpoint_and_recovers_without_copy_again(provider_type):
    store = AsyncInMemoryNetdiskRapidStore()
    client = SavedClient(store, provider_type.provider_id, timeout=True)
    provider = provider_type(client=client, store=store)
    credential = CredentialPayload(values={"cookie": "test", "access_token": "test"})
    current = task(provider_type.provider_id)
    with pytest.raises(TimeoutError):
        await provider.resolve(current, credential, None)
    records = await store.list_temp_resources(provider=provider.provider_id)
    assert len(records) == 1
    assert records[0].cleanup_status == "pending"
    assert records[0].provider_state["phase"] == "copy_requested"
    recovered = await provider_type(client=client, store=store).resolve(current, credential, None)
    assert client.copies == 1
    assert recovered.temp_resource is not None
    assert (await store.get_temp_resource(recovered.temp_resource.resource_id)).provider_state["phase"] == "verified"
    await provider.cleanup(recovered.temp_resource, credential, None)
    assert client.deleted == ["saved", "isolated"]


async def test_restore_receipt_rejects_source_id():
    assert _restored_file_id({"params": {"trace_file_ids": json.dumps({"source": "source"})}}, "source") == ""
    assert _restored_file_id({"file_id": "source"}, "source") == ""


async def test_thunder_browser_headers_and_share_captcha():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/v1/shield/captcha/init":
            return httpx.Response(200, json={"captcha_token": "new-captcha"})
        return httpx.Response(200, json={"pass_code_token": "share-token", "files": []})

    credential = CredentialPayload(
        values={"access_token": "test", "device_id": "device", "captcha_sign": "provided-sign", "captcha_timestamp": "1760000000000"}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        await ThunderWireClient(transport).list_share(share_id="share", parent_ref="0", password=None, credential=credential)
    assert requests[0].url.path == "/v1/shield/captcha/init"
    body = json.loads(requests[0].content)
    assert body["action"] == "get:/drive/v1/share"
    assert body["meta"]["user_id"] == "0"
    assert body["meta"]["captcha_sign"] == "provided-sign"
    assert requests[-1].headers["X-Client-ID"] == "ZUBzD9J_XPXfn7f7"
    assert requests[-1].headers["X-Client-Version"] == "1.40.0.7208"
    assert requests[-1].headers["X-Captcha-Token"] == "new-captcha"


@pytest.mark.parametrize("status_code", [200, 400])
async def test_thunder_invalid_refresh_token_requires_reauthorization_without_share_request(status_code):
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url.path == "/v1/auth/token"
        return httpx.Response(status_code, json={"error_code": 4126, "error": "invalid_grant", "error_description": "invalid refresh token"})

    credential = CredentialPayload(values={"access_token": "saved-access", "refresh_token": "expired-refresh"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = ThunderWireClient(transport)
        with pytest.raises(NetdiskRapidError) as error:
            await client.list_share(share_id="share", parent_ref="0", password=None, credential=credential)
    assert error.value.code == "NATIVE_AUTH_REQUIRED"
    assert len(requests) == 1
    assert client.pending_credential_update(credential) is None
    assert not client._access_token_cache


@pytest.mark.parametrize("persistent", [False, True])
async def test_expired_thunder_share_captcha_has_one_refresh(persistent):
    requests = []
    calls = 0

    def handle(request):
        nonlocal calls
        requests.append(request)
        if request.url.path == "/v1/shield/captcha/init":
            return httpx.Response(200, json={"captcha_token": "new-captcha"})
        calls += 1
        if calls == 1 or persistent:
            return httpx.Response(400, json={"error_code": 9, "error_description": "captcha expired"})
        return httpx.Response(200, json={"files": [], "pass_code_token": "token"})

    supplied = CredentialPayload(
        values={
            "access_token": "test",
            "device_id": "device",
            "captcha_token": "expired",
            "captcha_sign": "provided-sign",
            "captcha_timestamp": "1760000000000",
        }
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = ThunderWireClient(transport)
        if persistent:
            with pytest.raises(NetdiskRapidError) as error:
                await client.list_share(share_id="share", parent_ref="0", password=None, credential=supplied)
            assert error.value.code == "NATIVE_CAPTCHA_REQUIRED"
        else:
            await client.list_share(share_id="share", parent_ref="0", password=None, credential=supplied)
    assert len(requests) == 3
    assert requests[-1].headers["X-Captcha-Token"] == "new-captcha"


async def test_thunder_restore_uses_isolated_folder_and_receipt():
    requests = []

    def handle(request):
        requests.append(request)
        path = request.url.path
        if path == "/v1/user/me":
            return httpx.Response(200, json={"user_id": "official"})
        if path == "/drive/v1/share":
            return httpx.Response(200, json={"files": [], "pass_code_token": "share-token"})
        if path == "/drive/v1/share/restore":
            return httpx.Response(200, json={"params": {"trace_file_ids": json.dumps({"source": "saved"})}})
        if path == "/drive/v1/files" and request.method == "POST":
            return httpx.Response(200, json={"id": "isolated", "parent_id": "parent"})
        if path == "/drive/v1/files":
            return httpx.Response(
                200, json={"files": [{"id": "saved", "parent_id": "isolated", "name": "movie.mkv", "size": "4", "kind": "drive#file", "hash": "hash"}]}
            )
        raise AssertionError(path)

    credential = CredentialPayload(
        values={"access_token": "test", "device_id": "device", "captcha_token": "captcha", "temp_dir_id": "parent", "user_id": "untrusted"}
    )
    state = {
        "principal": "official",
        "parent_id": "parent",
        "folder_name": "unique",
        "folder_id": "isolated",
        "share_id": "share",
        "source_file_id": "source",
        "name": "movie.mkv",
        "size": 4,
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = ThunderWireClient(transport)
        assert await client.saved_context(credential) == {"principal": "official", "parent_id": "parent"}
        assert await client.create_saved_folder(state, credential) == "isolated"
        assert await client.copy_shared_file(state, None, credential) == {"file_id": "saved"}
        assert (await client.list_saved_files(state, credential))[0]["parent_id"] == "isolated"
    restore = next(r for r in requests if r.url.path.endswith("/restore"))
    assert json.loads(restore.content)["parent_id"] == "isolated"
    assert json.loads(restore.content)["file_ids"] == ["source"]


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider, ThunderNativeSourceProvider])
async def test_lost_folder_receipt_cannot_recreate_or_delete_same_name(provider_type):
    class LostFolderClient(SavedClient):
        folders = 0

        async def create_saved_folder(self, state, credential):
            self.folders += 1
            raise TimeoutError("mkdir may have succeeded")

    store = AsyncInMemoryNetdiskRapidStore()
    client = LostFolderClient(store, provider_type.provider_id)
    credential = CredentialPayload(values={"cookie": "test", "access_token": "test"})
    provider = provider_type(client=client, store=store)
    with pytest.raises(TimeoutError):
        await provider.resolve(task(provider.provider_id), credential, None)
    with pytest.raises(NetdiskRapidError) as error:
        await provider.resolve(task(provider.provider_id), credential, None)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"
    assert client.folders == 1
    assert client.deleted == []


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider, ThunderNativeSourceProvider])
async def test_background_cleanup_can_verify_lost_copy_receipt_before_deleting(provider_type):
    from datetime import timedelta

    store = AsyncInMemoryNetdiskRapidStore()
    client = SavedClient(store, provider_type.provider_id, timeout=True)
    credential = CredentialPayload(values={"cookie": "test", "access_token": "test"})
    provider = provider_type(client=client, store=store)
    with pytest.raises(TimeoutError):
        await provider.resolve(task(provider.provider_id), credential, None)
    record = (await store.list_temp_resources(provider=provider.provider_id))[0]
    now = datetime.now(UTC)
    claimed = await store.claim_temp_resource_cleanup(record.resource_id, now, now + timedelta(minutes=5))
    assert claimed is not None
    await provider.delete_temp_resource(claimed, credential)
    assert client.copies == 1
    assert client.deleted == ["saved", "isolated"]


@pytest.mark.parametrize("mutation", [{"id": "source"}, {"size": 5}, {"md5": "b" * 32}, {"parent_id": "parent"}])
async def test_copy_verification_rejects_original_wrong_size_hash_or_parent(mutation):
    store = AsyncInMemoryNetdiskRapidStore()
    client = SavedClient(store, "thunder", timeout=True)
    credential = CredentialPayload(values={"access_token": "test"})
    provider = ThunderNativeSourceProvider(client=client, store=store)
    with pytest.raises(TimeoutError):
        await provider.resolve(task("thunder"), credential, None)
    client.files[0].update(mutation)
    with pytest.raises(NetdiskRapidError) as error:
        await provider.resolve(task("thunder"), credential, None)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"
    assert client.copies == 1
    assert client.deleted == []


@pytest.mark.parametrize("persistent", [False, True])
async def test_thunder_expired_share_password_token_is_reacquired_once(persistent):
    tokens = 0
    details = 0
    requests = []

    def handle(request):
        nonlocal tokens, details
        requests.append(request)
        if request.url.path.endswith("/share"):
            tokens += 1
            return httpx.Response(200, json={"files": [], "pass_code_token": f"token-{tokens}"})
        if request.url.path.endswith("/share/detail"):
            details += 1
            if details == 1 or persistent:
                return httpx.Response(400, json={"error_code": 10008, "error_description": "pass_code_token expired"})
            return httpx.Response(200, json={"files": []})
        raise AssertionError(request.url)

    credential = CredentialPayload(values={"access_token": "test", "device_id": "device", "captcha_token": "captcha"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = ThunderWireClient(transport)
        if persistent:
            with pytest.raises(NetdiskRapidError) as error:
                await client.list_share(share_id="share", parent_ref="nested", password="1234", credential=credential)
            assert error.value.code == "NATIVE_SHARE_TOKEN_EXPIRED"
        else:
            await client.list_share(share_id="share", parent_ref="nested", password="1234", credential=credential)
    assert tokens == 2
    assert details == 2
    assert requests[-1].url.params["pass_code_token"] == "token-2"


class ThunderCleanupResolver:
    def __init__(self, credential, now):
        self.credential = credential
        self.now = now

    async def get_account(self, account_id):
        return SimpleNamespace(
            account_id=account_id,
            provider_id="thunder",
            display_name="test",
            status=AccountStatus.CONNECTED,
            principal_key="official",
            credential_revision=1,
            created_at=self.now,
            updated_at=self.now,
        )

    @asynccontextmanager
    async def lease_for_revision(self, account_id, *, expected_revision):
        yield self.credential

    @asynccontextmanager
    async def health_lease(self, *args, **kwargs):
        raise AssertionError("cleanup cannot get health lease")
        yield

    async def begin_health_refresh(self, *args, **kwargs):
        raise AssertionError("cleanup cannot refresh")

    async def save_health_refresh_checkpoint(self, *args, **kwargs):
        raise AssertionError("cleanup cannot refresh")

    async def finish_health_refresh(self, *args, **kwargs):
        raise AssertionError("cleanup cannot refresh")

    async def release_health_refresh(self, *args, **kwargs):
        raise AssertionError("cleanup cannot refresh")

    async def has_native_refresh(self, *args, **kwargs):
        return False

    async def has_health_refresh(self, *args, **kwargs):
        return False


async def test_thunder_cleanup_scope_does_not_refresh_and_validates_reads_as_cleanup():
    from services.netdisk_connections.native_refresh import native_credential_scope

    credential = CredentialPayload(
        values={
            "access_token": "saved-access",
            "refresh_token": "should-not-exchange",
            "device_id": "device",
            "captcha_token": "captcha",
            "temp_dir_id": "parent",
            "captcha_sign": "provided-sign",
            "captcha_timestamp": "1760000000000",
        },
        principal_key="official",
    )
    now = datetime.now(UTC)

    requests = []

    def handle(request):
        requests.append(request)
        assert request.url.path != "/v1/auth/token"
        if request.url.path == "/v1/user/me":
            return httpx.Response(200, json={"user_id": "official"})
        if request.url.path == "/v1/shield/captcha/init":
            return httpx.Response(200, json={"captcha_token": "cleanup-captcha"})
        return httpx.Response(200, json={"files": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        async with native_credential_scope(
            ThunderCleanupResolver(credential, now), "account", expected_revision=1, explicit=credential, refresh_allowed=False, cleanup_only=True
        ):
            client = ThunderWireClient(transport)
            assert await client.saved_context(credential) == {"principal": "official", "parent_id": "parent"}
            assert await client.list_saved_files({"folder_id": "isolated"}, credential) == []
            await client.delete_saved_file({"principal": "official"}, "saved", credential)
            await client.delete_saved_folder({"principal": "official", "folder_id": "isolated"}, credential)
    assert len(requests) == 6
    assert [request.method for request in requests if request.url.path.endswith("/trash")] == ["PATCH", "PATCH"]


async def test_thunder_legacy_stage_method_requires_durable_checkpoint_before_restore():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"params": {"trace_file_ids": '{"source":"saved"}'}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await ThunderWireClient(transport).stage_download(
                source={"id": "source", "share_id": "share", "share_token": "token"},
                password=None,
                credential=CredentialPayload(values={"access_token": "test", "temp_dir_id": "parent"}),
            )
    assert error.value.code == "NATIVE_TEMP_RESOURCE_CHECKPOINT_REQUIRED"
    assert requests == []


async def test_cleanup_completion_marker_failure_does_not_repeat_remote_deletion():
    from datetime import timedelta

    store = AsyncInMemoryNetdiskRapidStore()
    client = SavedClient(store, "thunder")
    credential = CredentialPayload(values={"access_token": "test"})
    provider = ThunderNativeSourceProvider(client=client, store=store)
    source = await provider.resolve(task("thunder"), credential, None)
    now = datetime.now(UTC)
    claimed = await store.release_and_claim_temp_resource_cleanup(
        source.temp_resource.resource_id, "task", now, now + timedelta(minutes=5), source.temp_resource.lifecycle_version
    )
    await provider.delete_temp_resource(claimed, credential)
    await store.mark_temp_cleanup_failed(claimed.resource_id, claimed.cleanup_claim_token, "marker write may have failed")
    retried = await store.claim_temp_resource_cleanup(claimed.resource_id, now, now + timedelta(minutes=5))
    assert retried is not None
    await provider.delete_temp_resource(retried, credential)
    assert client.deleted == ["saved", "isolated"]


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider])
async def test_direct_link_path_does_not_stage_source(provider_type):
    class DirectClient(SavedClient):
        async def get_download_url(self, **kwargs):
            return {"url": "https://pcs.baidu.com/file" if self.provider == "baidu" else "https://download.189.cn/file", "headers": {}}

        async def saved_context(self, credential):
            raise AssertionError("direct link must not stage")

    client = DirectClient(None, provider_type.provider_id)
    credential = CredentialPayload(values={"cookie": "test"})
    provider = provider_type(client=client)
    source = await provider.resolve(task(provider.provider_id), credential, None)
    assert source.temp_resource is None
    assert client.copies == 0


async def test_thunder_download_rejects_wrong_file_metadata():
    def handle(request):
        return httpx.Response(200, json={"id": "other", "web_content_link": "https://download.xunlei.com/other"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await ThunderWireClient(transport).get_download_url(
                source={"file_id": "saved"}, password=None, credential=CredentialPayload(values={"access_token": "test"})
            )
    assert error.value.code == "NATIVE_SOURCE_RESPONSE_INVALID"


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider])
async def test_direct_source_refresh_reacquires_expiring_url(provider_type):
    class DirectClient(SavedClient):
        calls = 0

        async def get_download_url(self, **kwargs):
            self.calls += 1
            return {"url": ("https://pcs.baidu.com/" if self.provider == "baidu" else "https://download.189.cn/") + str(self.calls), "headers": {}}

    client = DirectClient(None, provider_type.provider_id)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200))) as transport:
        provider = provider_type(client=client, http_client=transport)
        credential = CredentialPayload(values={"cookie": "test"})
        source = await provider.resolve(task(provider.provider_id), credential, None)
        await provider.refresh_content(source, credential, None)
        await provider.refresh_content(source, credential, None)
    assert client.calls == 3


@pytest.mark.parametrize("provider_type", [BaiduNativeSourceProvider, Cloud189NativeSourceProvider, ThunderNativeSourceProvider])
async def test_retry_replaces_cleaned_checkpoint_with_new_owned_copy(provider_type):
    from dataclasses import replace

    store = AsyncInMemoryNetdiskRapidStore()
    client = SavedClient(store, provider_type.provider_id)
    credential = CredentialPayload({"cookie": "test", "access_token": "test"})
    provider = provider_type(client=client, store=store)
    original_task = task(provider_type.provider_id)
    source = await provider.resolve(original_task, credential, None)
    await provider.cleanup(source.temp_resource, credential, None)
    old = await store.get_temp_resource(source.temp_resource.resource_id)
    assert old.cleanup_status == "done"
    retried_task = replace(original_task, run_no=2, source_temp_resource_id=None, source_temp_resource_version=None)
    new_source = await provider_type(client=client, store=store).resolve(retried_task, credential, None)
    current = await store.get_temp_resource(new_source.temp_resource.resource_id)
    assert current.cleanup_status == "pending" and current.initialization_pending is False
    assert current.lifecycle_version == old.lifecycle_version + 1
    assert client.copies == 2
    await provider.cleanup(new_source.temp_resource, credential, None)
    assert client.deleted == ["saved", "isolated", "saved", "isolated"]


async def test_thunder_staging_uses_official_sub_identity():
    def handle(request):
        return httpx.Response(200, json={"sub": "official", "status": "ACTIVE"})

    credential = CredentialPayload({"access_token": "synthetic", "temp_dir_id": "owned-temp"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await ThunderWireClient(http).saved_context(credential)
    assert result == {"principal": "official", "parent_id": "owned-temp"}


async def test_folder_creation_parses_nested_file_receipt_after_action_captcha():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/v1/shield/captcha/init":
            body = json.loads(request.content)
            assert body["action"] == "POST:/drive/v1/files"
            assert body["meta"]["user_id"] == "official"
            return httpx.Response(200, json={"captcha_token": "mkdir-captcha"})
        if request.headers.get("X-Captcha-Token") != "mkdir-captcha":
            return httpx.Response(400, json={"error_code": 9, "error": "captcha_invalid"})
        return httpx.Response(200, json={"file": {"id": "owned-folder", "name": "isolated", "parent_id": "parent", "kind": "drive#folder"}})

    credential = CredentialPayload(
        {
            "access_token": "synthetic",
            "device_id": "device",
            "user_id": "official",
            "captcha_token": "share-captcha",
            "captcha_sign": "sign",
            "captcha_timestamp": "123",
        }
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await ThunderWireClient(http).create_saved_folder({"principal": "official", "parent_id": "parent", "folder_name": "isolated"}, credential)
    assert result == "owned-folder"
    assert len(requests) == 2


async def test_folder_creation_unknown_response_never_repeats_mutation():
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/v1/shield/captcha/init":
            return httpx.Response(200, json={"captcha_token": "mkdir-captcha"})
        raise httpx.ReadTimeout("folder result unknown", request=request)

    credential = CredentialPayload(
        {"access_token": "synthetic", "device_id": "device", "user_id": "official", "captcha_sign": "sign", "captcha_timestamp": "123"}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError):
            await ThunderWireClient(http).create_saved_folder({"principal": "official", "parent_id": "parent", "folder_name": "isolated"}, credential)
    assert calls.count("/drive/v1/files") == 1


async def test_own_thunder_share_copies_verified_original_into_owned_folder():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/drive/v1/share":
            return httpx.Response(200, json={"pass_code_token": "share-token", "user_info": {"user_id": "official"}, "files": []})
        if request.url.path == "/drive/v1/files/source":
            return httpx.Response(200, json={"id": "source", "name": "movie.mkv", "size": "4", "kind": "drive#file", "hash": "original-hash"})
        if request.url.path == "/drive/v1/files:batchCopy":
            return httpx.Response(200, json={"task": {"id": "copy-task", "phase": "PHASE_TYPE_COMPLETE"}})
        return httpx.Response(400, json={"error_code": 9, "error": "file_restore_own"})

    state = {
        "principal": "official",
        "folder_id": "isolated",
        "share_id": "share",
        "source_file_id": "source",
        "name": "movie.mkv",
        "size": 4,
        "provider_hash": "original-hash",
    }
    cred = CredentialPayload({"access_token": "test", "user_id": "official", "captcha_token": "synthetic"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await ThunderWireClient(http).copy_shared_file(state, None, cred)
    assert result == {}
    assert not any(request.url.path == "/drive/v1/share/restore" for request in requests)
    copied = next(request for request in requests if request.url.path == "/drive/v1/files:batchCopy")
    assert copied.url.params["_from"] == ""
    assert json.loads(copied.content) == {"ids": ["source"], "space": "", "to": {"parent_id": "isolated", "space": ""}}
