from __future__ import annotations

import json

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.baidu import _BaiduContentHandle
from services.netdisk_rapid.native.providers.baidu_wire import BaiduWireClient
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


async def test_baidu_official_credentials_are_accepted_and_saved_encrypted():
    store = AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store)
    await credentials.configure_source(
        "baidu",
        {
            "cookie": "cookie=synthetic",
            "access_token": "official-synthetic",
            "refresh_token": "refresh-synthetic",
            "client_id": "client",
            "client_secret": "secret",
        },
    )
    async with credentials.lease("baidu") as credential:
        assert credential.values["access_token"] == "official-synthetic"
    assert "official-synthetic" not in json.dumps(list(store._credential_memory.values()))


async def test_official_saved_download_uses_file_id_and_preserves_required_user_agent():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/rest/2.0/xpan/multimedia":
            return httpx.Response(
                200, json={"errno": 0, "list": [{"fs_id": 90, "size": 4, "dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file?method=download"}]}
            )
        if request.method == "HEAD":
            return httpx.Response(302, headers={"Location": "https://bdd0.baidupcs.com/original.bin?key=synthetic"})
        assert request.headers["User-Agent"] == "pan.baidu.com"
        assert not request.headers.get("Cookie") and not request.headers.get("Authorization")
        return httpx.Response(206, content=b"data", headers={"Content-Range": "bytes 0-3/4"})

    credential = CredentialPayload({"cookie": "cookie=synthetic", "access_token": "official-synthetic"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await BaiduWireClient(http).get_saved_download_url({"folder_id": "/temp/owned", "name": "original.bin", "size": 4}, "90", credential)
        content = _BaiduContentHandle(url=result["url"], headers=result["headers"], size=4, http_client=http, allowed_hosts={".baidupcs.com"})
        assert await content.read_range(0, 4) == b"data"
    assert requests[0].url.params["fsids"] == "[90]"
    assert requests[0].url.params["access_token"] == "official-synthetic"
    assert requests[1].method == "HEAD" and requests[1].url.params["access_token"] == "official-synthetic"
    assert len(requests) == 3


async def test_official_signed_pcs_file_path_keeps_token_on_official_head_only():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/rest/2.0/xpan/multimedia":
            return httpx.Response(
                200, json={"errno": 0, "list": [{"fs_id": 90, "size": 4, "dlink": "https://d.pcs.baidu.com/file/synthetic?fid=90&sign=signed"}]}
            )
        return httpx.Response(302, headers={"Location": "https://bdd0.baidupcs.com/original.bin?key=synthetic"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await BaiduWireClient(http).get_saved_download_url(
            {"name": "original.bin", "size": 4}, "90", CredentialPayload({"access_token": "official-synthetic"})
        )

    assert requests[1].url.path == "/file/synthetic"
    assert requests[1].url.params["access_token"] == "official-synthetic"
    assert requests[1].url.params["sign"] == "signed"
    assert not requests[1].headers.get("Cookie") and not requests[1].headers.get("Authorization")
    assert result == {"url": "https://bdd0.baidupcs.com/original.bin?key=synthetic", "headers": {"User-Agent": "pan.baidu.com"}}


async def test_official_direct_link_requires_the_share_to_belong_to_verified_account():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "owner", "shareid": "sid", "seckey": "key", "list": []}})
        if request.url.path == "/rest/2.0/membership/user/info":
            return httpx.Response(200, json={"error_code": 0, "user_info": {"loginstate": 1, "uk": "owner"}})
        if request.url.path == "/rest/2.0/xpan/multimedia":
            return httpx.Response(200, json={"errno": 0, "list": [{"fs_id": 12, "size": 4, "dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file"}]})
        if request.method == "HEAD":
            return httpx.Response(302, headers={"Location": "https://bdd0.baidupcs.com/original.bin"})
        return httpx.Response(200, json={"errno": 2})

    credential = CredentialPayload({"cookie": "cookie=synthetic", "access_token": "official-synthetic"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        result = await BaiduWireClient(http).get_download_url(
            source={"id": "12", "size": 4, "name": "original.bin", "share_id": "1share"}, password=None, credential=credential
        )
    assert result["url"] == "https://bdd0.baidupcs.com/original.bin"
    assert not any(request.url.path == "/api/sharedownload" for request in requests)


@pytest.mark.parametrize("fault", ["wrong_id", "wrong_size", "foreign_redirect", "refresh_denied"])
async def test_official_download_rejects_invalid_receipts_and_does_not_use_cookie_after_refresh_error(fault):
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/rest/2.0/xpan/multimedia":
            if fault == "refresh_denied":
                return httpx.Response(400, json={"errno": -6})
            return httpx.Response(
                200,
                json={
                    "errno": 0,
                    "list": [
                        {
                            "fs_id": 99 if fault == "wrong_id" else 90,
                            "size": 5 if fault == "wrong_size" else 4,
                            "dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file",
                        }
                    ],
                },
            )
        if request.url.path == "/oauth/2.0/token":
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(302, headers={"Location": "https://untrusted.invalid/file"})

    credential = CredentialPayload(
        {"cookie": "cookie=synthetic", "access_token": "official-synthetic", "refresh_token": "refresh", "client_id": "client", "client_secret": "secret"}
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError):
            await BaiduWireClient(http).get_saved_download_url({"size": 4, "folder_id": "/temp/owned", "name": "original.bin"}, "90", credential)
    assert not any(request.url.path == "/api/filemetas" for request in requests)


async def test_provider_resolve_then_content_reuses_rotated_official_token():
    from datetime import UTC, datetime

    from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
    from services.netdisk_rapid.native.providers.baidu import BaiduNativeSourceProvider

    store = AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store)
    await credentials.configure_source(
        "baidu", {"cookie": "cookie=synthetic", "access_token": "old-access", "refresh_token": "old-refresh", "client_id": "client", "client_secret": "secret"}
    )
    now = datetime.now(UTC)
    task = TransferTaskRecord(
        "task",
        "provider_share_entry",
        "baidu_share",
        "baidu:share:12",
        "/original.bin",
        "115_normal",
        "100",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NATIVE,
        TaskStatus.PENDING,
        now,
        now,
        source_share_id="1share",
        source_entry_ref="12",
        source_entry_path="/original.bin",
        source_account_id="baidu",
        source_credential_revision=1,
    )
    refresh_tokens = []

    def handle(request):
        if request.url.path == "/share/wxlist":
            return httpx.Response(
                200,
                json={
                    "errno": 0,
                    "data": {
                        "uk": "owner",
                        "shareid": "sid",
                        "seckey": "key",
                        "list": [{"fs_id": 12, "server_filename": "original.bin", "path": "/original.bin", "size": 4, "isdir": 0}],
                    },
                },
            )
        if request.url.path == "/rest/2.0/membership/user/info":
            return httpx.Response(200, json={"error_code": 0, "user_info": {"loginstate": 1, "uk": "owner"}})
        if request.url.path == "/oauth/2.0/token":
            refresh_tokens.append(request.url.params["refresh_token"])
            if len(refresh_tokens) > 1:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh"})
        if request.url.path == "/rest/2.0/xpan/multimedia":
            if request.url.params["access_token"] == "old-access":
                return httpx.Response(400, json={"errno": -6})
            return httpx.Response(200, json={"errno": 0, "list": [{"fs_id": 12, "size": 4, "dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file"}]})
        if request.method == "HEAD":
            return httpx.Response(302, headers={"Location": "https://bdd0.baidupcs.com/file"})
        return httpx.Response(206, content=b"data", headers={"Content-Range": "bytes 0-3/4"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http, credentials.lease("baidu") as credential:
        provider = BaiduNativeSourceProvider(http_client=http, credential_resolver=credentials, store=store)
        source = await provider.resolve(task, credential, None)
        content = await provider.refresh_content(source, credential, None)
        assert await content.read_range(0, 4) == b"data"
    assert refresh_tokens == ["old-refresh"]
    async with credentials.lease("baidu") as updated:
        assert updated.values["access_token"] == "new-access"
        assert updated.values["refresh_token"] == "new-refresh"


@pytest.mark.parametrize("location", ["https://bdd0.baidupcs.com/file?access_token=account-token&key=signed", "/file?access_token=account-token&key=signed"])
async def test_official_download_rejects_account_token_in_cdn_redirect(location):
    requests = []

    def handle(request):
        requests.append(request)
        if request.method == "HEAD":
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200, json={"errno": 0, "list": [{"fs_id": 90, "size": 4, "dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="SOURCE_URL_BLOCKED"):
            await BaiduWireClient(http).get_saved_download_url({"size": 4}, "90", CredentialPayload({"access_token": "account-token"}))
    assert len(requests) == 2


@pytest.mark.parametrize("dlink", ["https://tenant.bcebos.com/file", "https://bdd0.baidupcs.com/file", "https://d.pcs.baidu.com/other/path"])
async def test_account_token_is_sent_only_to_official_pcs_endpoint(dlink):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"errno": 0, "list": [{"fs_id": 90, "size": 4, "dlink": dlink}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="SOURCE_URL_BLOCKED"):
            await BaiduWireClient(http).get_saved_download_url({"size": 4}, "90", CredentialPayload({"access_token": "account-token"}))
    assert len(requests) == 1
