from __future__ import annotations

import hashlib
import hmac
import json
from urllib.parse import parse_qs

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.cloud189_wire import Cloud189WireClient

pytestmark = pytest.mark.asyncio


async def test_get_share_link_resolves_location_without_sending_cookie_to_download_host():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path.endswith("getShareInfoByCodeV2.action"):
            return httpx.Response(200, json={"fileId": "source", "shareId": "sid", "isFolder": False})
        if request.url.path.endswith("getNewVlcVideoPlayUrl.action"):
            return httpx.Response(200, json={"normal": {"url": "https://cloud.189.cn/download-portal"}})
        if request.url.path == "/download-portal":
            return httpx.Response(302, headers={"Location": "https://download.189.cn/original"})
        raise AssertionError(request.url)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await Cloud189WireClient(transport).get_download_url(
            source={"share_id": "share", "id": "source"}, password=None, credential=CredentialPayload(values={"cookie": "test"})
        )
    assert result["url"] == "https://download.189.cn/original"
    assert requests[-1].url.params["fileId"] == "source"
    assert "Cookie" not in result["headers"]


@pytest.mark.parametrize("status", [4, 2])
async def test_signed_share_save_and_bounded_batch_status(status):
    requests = []
    state = {
        "principal": "user",
        "parent_id": "parent",
        "folder_id": "isolated",
        "folder_name": "isolated-name",
        "share_id": "share",
        "source_file_id": "source",
        "name": "movie.mkv",
        "size": 4,
    }

    def handle(request):
        requests.append(request)
        path = request.url.path
        if path.endswith("getShareInfoByCodeV2.action"):
            return httpx.Response(200, json={"fileId": "source", "shareId": "sid", "isFolder": False})
        if path == "/createFolder.action":
            return httpx.Response(200, json={"id": "isolated"})
        if path == "/batch/createBatchTask.action":
            return httpx.Response(200, json={"taskId": "job"})
        if path == "/batch/checkBatchTask.action":
            return httpx.Response(200, json={"taskStatus": status, "successedFileIdList": ["saved"]})
        if path == "/listFiles.action":
            return httpx.Response(200, json={"fileListAO": {"count": 1, "folderList": [], "fileList": [{"id": "saved", "name": "movie.mkv", "size": 4}]}})
        raise AssertionError(path)

    credential = CredentialPayload(values={"session_key": "test-key", "session_secret": "test-secret", "temp_dir_id": "parent"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = Cloud189WireClient(transport)
        assert await client.create_saved_folder(state, credential) == "isolated"
        receipt = await client.copy_shared_file(state, None, credential)
        assert receipt == {"task_id": "job"}
        state["receipt"] = receipt
        if status == 2:
            with pytest.raises(NetdiskRapidError) as error:
                await client.poll_saved_copy(state, credential)
            assert error.value.code == "NATIVE_TEMP_RESOURCE_CONFLICT"
        else:
            await client.poll_saved_copy(state, credential)
        assert (await client.list_saved_files(state, credential))[0]["parent_id"] == "isolated"
    req = next(r for r in requests if r.url.path == "/batch/createBatchTask.action")
    body = parse_qs(req.content.decode())
    assert body["type"] == ["SHARE_SAVE"]
    assert body["targetFolderId"] == ["isolated"]
    assert body["shareId"] == ["sid"]
    assert json.loads(body["taskInfos"][0]) == [{"fileId": "source", "fileName": "movie.mkv", "isFolder": 0}]
    material = f"SessionKey=test-key&Operate=POST&RequestURI={req.url.path}&Date={req.headers['Date']}"
    assert req.headers["Signature"] == hmac.new(b"test-secret", material.encode(), hashlib.sha1).hexdigest().upper()


async def test_cloud189_source_tree_allows_anonymous_share_reads():
    from services.netdisk_rapid.models import DetectedShare
    from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider

    class Resolver:
        async def get_optional_default_credential(self, provider, **kwargs):
            return None

    def handle(request):
        assert "Cookie" not in request.headers
        return httpx.Response(200, json={"fileId": "source", "shareId": "sid", "isFolder": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        provider = Cloud189NativeSourceProvider(http_client=transport, credential_resolver=Resolver())
        result = await provider.resolve_root(
            DetectedShare(provider="189_share", share_id="share", password=None, raw_url="https://cloud.189.cn/t/share", confidence="high"), access_secret=None
        )
    assert result.locator.entry_ref == "0"


async def test_cloud189_missing_cookie_reports_direct_unavailable_for_session_fallback():
    credential = CredentialPayload(values={"session_key": "key", "session_secret": "secret", "temp_dir_id": "parent"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"fileId": "source", "shareId": "sid"}))) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await Cloud189WireClient(transport).get_download_url(source={"id": "source", "share_id": "share"}, password=None, credential=credential)
    assert error.value.code == "NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE"


async def test_signed_account_identity_accepts_official_user_md5():
    principal = "A" * 32

    def handle(request):
        return httpx.Response(200, json={"res_code": 0, "uMd5": principal, "available": 1000, "capacity": 2000})

    material = CredentialPayload({"session_key": "test-key", "session_secret": "test-secret", "temp_dir_id": "parent"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        context = await Cloud189WireClient(http).saved_context(material)
    assert context == {"principal": principal, "parent_id": "parent"}


@pytest.mark.parametrize("fault", ["wrong-principal", "invalid-md5", "masked-login-only"])
async def test_signed_account_identity_rejects_changed_or_unverifiable_user(fault):
    principal = "A" * 32
    payload = {"res_code": 0, "uMd5": principal}
    if fault == "invalid-md5":
        payload["uMd5"] = "not-an-account-id"
    elif fault == "masked-login-only":
        payload = {"res_code": 0, "loginName": "138****0000"}
    credential = CredentialPayload(
        {"session_key": "test-key", "session_secret": "test-secret", "temp_dir_id": "parent"}, "B" * 32 if fault == "wrong-principal" else None
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))) as http:
        with pytest.raises(NetdiskRapidError) as error:
            await Cloud189WireClient(http).saved_context(credential)
    assert error.value.code == ("NATIVE_ACCOUNT_UNAVAILABLE" if fault == "wrong-principal" else "NATIVE_AUTH_REQUIRED")


async def test_official_saved_download_allows_ctyunxs_original_redirect():
    from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider

    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/getFileDownloadUrl.action":
            return httpx.Response(200, json={"res_code": 0, "fileDownloadUrl": "https://download.cloud.189.cn/file/downloadFile.action"})
        if request.url.host == "download.cloud.189.cn":
            return httpx.Response(302, headers={"Location": "https://media-qhxn-fj-person.qh6oss.ctyunxs.cn/original"})
        assert not request.headers.get("Cookie")
        assert not request.headers.get("SessionKey")
        return httpx.Response(206, content=b"data", headers={"Content-Range": "bytes 0-3/4"})

    material = CredentialPayload({"session_key": "test-key", "session_secret": "test-secret"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = Cloud189WireClient(http)
        result = await client.get_saved_download_url({}, "saved", material)
        provider = Cloud189NativeSourceProvider(http_client=http)
        content = provider.content_handle_class(
            url=result["url"], headers=result["headers"], size=4, http_client=http, allowed_hosts=set(provider.allowed_download_hosts)
        )
        assert await content.read_range(0, 4) == b"data"
    assert requests[-1].url.host == "media-qhxn-fj-person.qh6oss.ctyunxs.cn"
