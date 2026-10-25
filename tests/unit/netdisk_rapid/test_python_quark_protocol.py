from __future__ import annotations

import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.native.providers.quark_uc import QuarkNativeSourceProvider, UcNativeSourceProvider
from services.netdisk_rapid.quark_share_client import QuarkShareClient, QuarkShareEntry, QuarkShareSession
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio
ENTRY = QuarkShareEntry("shared-file", "0", "original.bin", 4, False, "share-fid-token")
SESSION = QuarkShareSession("share", "share-token")


@pytest.fixture(autouse=True)
def immediate_provider_polling(monkeypatch):
    async def no_delay(seconds):
        return None

    monkeypatch.setattr("services.netdisk_rapid.quark_share_client.asyncio.sleep", no_delay)


def task(provider="quark"):
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task",
        source_type="provider_share_entry",
        provider=provider,
        source_identity=f"{provider}:share:shared-file",
        source_path="/original.bin",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.TARGET_HASH_RAPID,
        material_mode=MaterialMode.STRICT_RAPID,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_share_id="share",
        source_entry_ref=ENTRY.fid,
        source_entry_path="/original.bin",
    )


async def test_share_download_uses_file_download_with_share_fields():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"status": 200, "code": 0, "data": [{"download_url": "https://download.quark.cn/original.bin"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        await QuarkShareClient(transport).download_entry(SESSION, ENTRY, "cookie")
    assert requests[0].url.path == "/1/clouddrive/file/download"
    assert json.loads(requests[0].content) == {
        "fids": [ENTRY.fid],
        "fids_token": [ENTRY.fid_token],
        "pwd_id": SESSION.share_id,
        "stoken": SESSION.stoken,
        "speedup_session": "",
    }


async def test_token_requests_share_for_transfer_and_rolls_puus_cookie():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, headers={"Set-Cookie": "__puus=new; Path=/"}, json={"status": 200, "code": 0, "data": {"stoken": "share-token"}})
        return httpx.Response(200, json={"status": 200, "code": 0, "data": [{"download_url": "https://download.quark.cn/original.bin"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = QuarkShareClient(transport)
        session = await client.open_share("share", None, "sid=keep; __puus=old")
        link = await client.download_entry(session, ENTRY, "sid=keep; __puus=old")
    assert json.loads(requests[0].content)["share_for_transfer"] is True
    assert requests[1].headers["Cookie"] == "sid=keep; __puus=new"
    assert link.headers["Cookie"] == "sid=keep; __puus=new"


async def test_save_uses_share_root_parent_and_explicit_single_file_fields():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"status": 200, "code": 0, "data": {"task_id": "save-task"}})

    entry = replace(ENTRY, parent_fid="owner-private-folder")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await QuarkShareClient(transport).save_entry(SESSION, entry, "owned-temp", "cookie")
    body = json.loads(requests[0].content)
    assert result == "save-task"
    assert body["pdir_fid"] == "0"
    assert body["exclude_fids"] == []
    assert body["pdir_save_all"] is False
    assert body["fid_list"] == [entry.fid] and body["to_pdir_fid"] == "owned-temp"


async def test_quark_direct_original_link_avoids_temp_copy_when_enabled():
    protocol = QuarkProtocol()
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as http:
        provider = QuarkNativeSourceProvider(http_client=http, cookie="cookie", store=store)
        provider.direct_download_first = True
        source = await provider.resolve(task(), None, None)
    assert source.temp_resource is None
    assert protocol.count("/share/sharepage/save") == 0
    assert protocol.count("/file") == 0
    assert protocol.count("/file/download") == 1
    download = next(request for request in protocol.requests if request.url.path.endswith("/file/download"))
    assert json.loads(download.content)["pwd_id"] == SESSION.share_id
    assert source.content is not None


async def test_uc_anonymous_share_lists_and_downloads_original_without_copy():
    requests = []

    def handle(request):
        requests.append(request)
        assert not request.headers.get("Cookie")
        path = request.url.path
        if path.endswith("/token"):
            data = {"stoken": "anonymous-token"}
        elif path.endswith("/detail"):
            data = {"list": [{"fid": "shared-file", "pdir_fid": "0", "file_name": "original.bin", "size": 4, "dir": False, "share_fid_token": "file-token"}]}
        elif path.endswith("/download"):
            data = [{"download_url": "https://dl-uf-sz.pds.uc.cn/file"}]
        else:
            raise AssertionError("anonymous share must not save a copy")
        return httpx.Response(200, json={"status": 200, "code": 0, "data": data})

    class Resolver:
        async def get_provider_default(self, provider):
            return None

    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        provider = UcNativeSourceProvider(http_client=http, credential_resolver=Resolver(), store=store)
        provider.direct_download_first = True
        source = await provider.resolve(task("uc"), None, None)
    assert source.temp_resource is None
    assert source.content is not None
    assert store._temp_resources == {}
    assert requests[-1].url.path.endswith("/file/download")


async def test_uc_anonymous_direct_rejection_stops_before_creating_folder():
    requests = []

    def handle(request):
        requests.append(request)
        path = request.url.path
        if path.endswith("/token"):
            data = {"stoken": "anonymous-token"}
        elif path.endswith("/detail"):
            data = {"list": [{"fid": "shared-file", "pdir_fid": "0", "file_name": "original.bin", "size": 4, "dir": False, "share_fid_token": "file-token"}]}
        elif path.endswith("/download"):
            return httpx.Response(403, json={"status": 403, "code": 31001})
        else:
            raise AssertionError("anonymous share must not create a folder")
        return httpx.Response(200, json={"status": 200, "code": 0, "data": data})

    class Resolver:
        async def get_provider_default(self, provider):
            return None

    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        provider = UcNativeSourceProvider(http_client=http, credential_resolver=Resolver(), store=store)
        provider.direct_download_first = True
        with pytest.raises(NetdiskRapidError) as error:
            await provider.resolve(task("uc"), None, None)
    assert error.value.code == "NATIVE_ACCOUNT_UNAVAILABLE"
    assert requests[-1].url.path.endswith("/file/download")
    assert store._temp_resources == {}


async def test_uc_preserves_existing_default_credential_lease():
    class Resolver:
        @asynccontextmanager
        async def get_default_credential(self, provider):
            assert provider == "uc"
            yield CredentialPayload({"cookie": "provided-uc-cookie"})

    async with httpx.AsyncClient() as http:
        provider = UcNativeSourceProvider(http_client=http, credential_resolver=Resolver())
        async with provider._cookie_lease(None) as cookie:
            assert cookie == "provided-uc-cookie"


@pytest.mark.parametrize("provider", ["quark", "uc"])
async def test_api_and_original_download_use_matching_provider_user_agent(provider):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"status": 200, "code": 0, "data": [{"download_url": f"https://download.{provider}.cn/file"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await QuarkShareClient(transport, provider=provider).download_entry(None, ENTRY, "cookie")
    assert result.headers["User-Agent"] == requests[0].headers["User-Agent"]
    assert f"{provider}-cloud-drive" in result.headers["User-Agent"]


class QuarkProtocol:
    def __init__(self, *, incomplete=False, lost_response=False, wrong_folder=False, created_folder="isolated-folder"):
        self.requests = []
        self.incomplete = incomplete
        self.lost_response = lost_response
        self.wrong_folder = wrong_folder
        self.created_folder = created_folder

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        data = {}
        if path.endswith("/share/sharepage/token"):
            data = {"stoken": SESSION.stoken}
        elif path.endswith("/share/sharepage/detail"):
            data = {
                "list": [
                    {
                        "fid": ENTRY.fid,
                        "pdir_fid": ENTRY.parent_fid,
                        "file_name": ENTRY.name,
                        "size": ENTRY.size,
                        "dir": False,
                        "share_fid_token": ENTRY.fid_token,
                    }
                ]
            }
        elif path.endswith("/file"):
            data = {"fid": self.created_folder}
        elif path.endswith("/share/sharepage/save"):
            if self.lost_response:
                raise httpx.ReadTimeout("response lost", request=request)
            data = {"task_id": "provider-save-task"}
        elif path.endswith("/task"):
            data = (
                {"status": 1}
                if self.incomplete
                else {
                    "status": 2,
                    "save_as": {"save_as_top_fids": ["new-account-file"], "to_pdir_fid": "wrong-folder" if self.wrong_folder else "isolated-folder"},
                }
            )
        elif path.endswith(("/file/download", "/file/share/download")):
            data = [{"download_url": "https://download.quark.cn/original.bin"}]
        elif path.endswith("/file/delete"):
            data = {}
        else:
            raise AssertionError(path)
        return httpx.Response(200, json={"status": 200, "code": 0, "data": data})

    def count(self, suffix):
        return sum(request.url.path.endswith(suffix) for request in self.requests)


@pytest.mark.parametrize("provider_class", [QuarkNativeSourceProvider, UcNativeSourceProvider])
async def test_native_save_polls_and_downloads_new_account_fid(provider_class):
    protocol = QuarkProtocol()
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = provider_class(http_client=transport, cookie="cookie", store=store)
        source = await provider.resolve(task(provider.provider_id), None, None)
    assert protocol.count("/task") == 1
    download = next(request for request in protocol.requests if request.url.path.endswith("/file/download"))
    assert json.loads(download.content) == {"fids": ["new-account-file"]}
    record = await store.get_temp_resource(source.temp_resource.resource_id)
    assert record.provider_state["staged_fid"] == "new-account-file"
    assert record.provider_state["save_task_id"] == "provider-save-task"
    assert record.initialization_pending is False
    assert protocol.count("/file/delete") == 0


async def test_restart_after_pending_save_polls_existing_task_without_resaving():
    protocol = QuarkProtocol(incomplete=True)
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store)
        with pytest.raises(NetdiskRapidError) as error:
            await provider.resolve(task(), None, None)
        assert error.value.code == "QUARK_SAVE_TASK_PENDING"
        assert protocol.count("/file/delete") == 0
        protocol.incomplete = False
        restarted = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store)
        restarted.direct_download_first = True
        source = await restarted.resolve(task(), None, None)
    assert source.size == 4
    assert protocol.count("/share/sharepage/save") == 1
    assert protocol.count("/file") == 1
    assert source.temp_resource is not None
    download = next(request for request in protocol.requests if request.url.path.endswith("/file/download"))
    assert "pwd_id" not in json.loads(download.content)


async def test_unknown_save_outcome_blocks_resubmit_and_keeps_isolated_folder():
    protocol = QuarkProtocol(lost_response=True)
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store)
        with pytest.raises(NetdiskRapidError):
            await provider.resolve(task(), None, None)
        assert protocol.count("/file/delete") == 0
        with pytest.raises(NetdiskRapidError) as error:
            await QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store).resolve(task(), None, None)
        assert error.value.code == "QUARK_SAVE_OUTCOME_UNKNOWN"
    assert protocol.count("/share/sharepage/save") == 1


async def test_save_task_wrong_parent_is_rejected_without_downloading_or_deleting():
    protocol = QuarkProtocol(wrong_folder=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=AsyncInMemoryNetdiskRapidStore())
        with pytest.raises(NetdiskRapidError) as error:
            await provider.resolve(task(), None, None)
    assert error.value.code == "QUARK_SAVE_TASK_INVALID"
    assert protocol.count("/file/download") == 0
    assert protocol.count("/file/delete") == 0


class CookieStore:
    def __init__(self):
        self.credential = CredentialPayload(values={"cookie": "sid=keep; __puus=old"}, principal_key="account")
        self.revision = 1
        self.updates = []

    async def get_provider_default(self, provider):
        return provider

    async def get_account(self, account_id):
        return SimpleNamespace(provider_id=account_id, credential_revision=self.revision)

    @asynccontextmanager
    async def lease(self, account_id):
        yield self.credential

    async def update_credential(self, account_id, expected_revision, credential):
        assert expected_revision == self.revision
        self.credential = credential
        self.revision += 1
        self.updates.append((account_id, credential))


async def test_rolling_cookie_is_persisted_to_owned_credential_revision():
    store = CookieStore()

    def handle(request):
        return httpx.Response(200, headers={"Set-Cookie": "__puus=new; Path=/"}, json={"status": 200, "code": 0, "data": {"stoken": "share-token"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, credential_resolver=store)
        async with provider._cookie_lease(None) as cookie:
            await provider.client.open_share("share", None, cookie)
    assert len(store.updates) == 1
    assert store.credential.values["cookie"] == "sid=keep; __puus=new"
    assert store.credential.principal_key == "account"


async def test_unknown_pending_save_cannot_be_deleted_by_cleanup():
    from services.netdisk_rapid.native.content import NativeTempResource

    protocol = QuarkProtocol(lost_response=True)
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store)
        with pytest.raises(NetdiskRapidError):
            await provider.resolve(task(), None, None)
        record = provider._new_temp_resource(task(), provider._task_locator(task()), ENTRY)
        record = await store.get_temp_resource(record.resource_id)
        resource = NativeTempResource(record.resource_id, "quark_saved_folder", lifecycle_version=record.lifecycle_version, owner_id="task")
        with pytest.raises(NetdiskRapidError) as error:
            await provider.cleanup(resource, None, None)
        assert error.value.code == "QUARK_SAVE_OUTCOME_UNKNOWN"
        # A cleaner can clear initialization_pending while preserving provider evidence.
        with pytest.raises(NetdiskRapidError) as cleanup_error:
            await provider.delete_temp_resource(replace(record, cleanup_status="cleaning", initialization_pending=False), None)
        assert cleanup_error.value.code == "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"
    assert protocol.count("/file/delete") == 0


async def test_sqlite_restart_resumes_completed_save_without_repeating_write(tmp_path):
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

    protocol = QuarkProtocol()
    path = tmp_path / "runtime.db"
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=PersistentNetdiskRapidStore(path))
        source = await provider.resolve(task(), None, None)
        resumed = await QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=PersistentNetdiskRapidStore(path)).resolve(task(), None, None)
    assert source.temp_resource.resource_id == resumed.temp_resource.resource_id
    assert protocol.count("/share/sharepage/save") == 1
    assert protocol.count("/file") == 1


async def test_cookie_rotation_can_cleanup_with_original_lease_material():
    cookie_store = CookieStore()
    original = cookie_store.credential
    protocol = QuarkProtocol()

    def handle(request):
        response = protocol(request)
        if request.url.path.endswith("/share/sharepage/token"):
            response.headers["Set-Cookie"] = "__puus=new; Path=/"
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, store=AsyncInMemoryNetdiskRapidStore(), credential_resolver=cookie_store)
        source = await provider.resolve(replace(task(), source_account_id="quark", source_credential_revision=1), original, None)
        await provider.cleanup(source.temp_resource, original, None)
    assert protocol.count("/file/delete") == 1


@pytest.mark.parametrize("folder", ["0", ENTRY.fid, ENTRY.parent_fid])
async def test_untrusted_created_folder_id_cannot_write_or_delete_source(folder):
    protocol = QuarkProtocol(created_folder=folder)
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=AsyncInMemoryNetdiskRapidStore())
        with pytest.raises(NetdiskRapidError) as error:
            await provider.resolve(task(), None, None)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_INVALID"
    assert protocol.count("/share/sharepage/save") == 0
    assert protocol.count("/file/delete") == 0


async def test_stale_checkpoint_owner_does_not_submit_save():
    class ConflictingStore(AsyncInMemoryNetdiskRapidStore):
        async def checkpoint_temp_resource(self, *args, **kwargs):
            return None

    protocol = QuarkProtocol()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=ConflictingStore())
        with pytest.raises(NetdiskRapidError) as error:
            await provider.resolve(task(), None, None)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_NOT_OWNED"
    assert protocol.count("/share/sharepage/save") == 0


async def test_cleanup_cannot_delete_id_without_owned_folder_evidence():
    protocol = QuarkProtocol()
    store = AsyncInMemoryNetdiskRapidStore()
    async with httpx.AsyncClient(transport=httpx.MockTransport(protocol)) as transport:
        provider = QuarkNativeSourceProvider(http_client=transport, cookie="cookie", store=store)
        source = await provider.resolve(task(), None, None)
        record = await store.get_temp_resource(source.temp_resource.resource_id)
        with pytest.raises(NetdiskRapidError) as error:
            await provider.delete_temp_resource(replace(record, cleanup_status="cleaning", file_id=ENTRY.fid), None)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_INVALID"
    assert protocol.count("/file/delete") == 0


async def test_save_polling_waits_for_later_completion_within_provider_budget(monkeypatch):
    requests = []

    async def no_delay(seconds):
        return None

    monkeypatch.setattr("services.netdisk_rapid.quark_share_client.asyncio.sleep", no_delay)

    def handle(request):
        requests.append(request)
        data = {"status": 1} if len(requests) < 7 else {"status": 2, "save_as": {"save_as_top_fids": ["new-file"], "to_pdir_fid": "isolated-folder"}}
        return httpx.Response(200, json={"status": 200, "code": 0, "data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await QuarkShareClient(transport).wait_save_task("save-task", "isolated-folder", "cookie")
    assert result == "new-file"
    assert [request.url.params["retry_index"] for request in requests] == [str(index) for index in range(1, 8)]
