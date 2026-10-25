from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.baidu_wire import BaiduWireClient

pytestmark = pytest.mark.asyncio


async def test_wxlist_uses_shorturl_without_s_prefix_and_directory_path():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "uk": "owner",
                    "shareid": "sid",
                    "seckey": "key",
                    "list": [{"fs_id": 22, "server_filename": "nested", "path": "/nested", "isdir": 1, "size": 0}],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = BaiduWireClient(transport)
        listing = await client.list_share(share_id="1short", parent_ref="0", password=None, credential=CredentialPayload(values={"cookie": "test"}))
        await client.list_share(
            share_id="1short", parent_ref=listing["items"][0]["list_ref"], password=None, credential=CredentialPayload(values={"cookie": "test"})
        )
    assert parse_qs(requests[0].content.decode())["shorturl"] == ["short"]
    assert parse_qs(requests[1].content.decode())["dir"] == ["/nested"]


async def test_password_share_uses_verify_cookie_then_standard_list_and_metadata():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/share/verify":
            return httpx.Response(200, json={"errno": 0, "randsk": "share-access"})
        if request.url.path == "/share/list":
            assert "BDCLND=share-access" in request.headers["cookie"]
            return httpx.Response(
                200,
                json={
                    "errno": 0,
                    "share_id": 77,
                    "uk": 88,
                    "cur_total": 1,
                    "list": [{"fs_id": 12, "server_filename": "original.heic", "size": "4796050", "isdir": "0", "md5": "A" * 32, "path": "/original.heic"}],
                },
            )
        raise AssertionError(request.url.path)

    credential = CredentialPayload({"cookie": "account=secret"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = BaiduWireClient(http)
        listing = await client.list_share(share_id="1synthetic", parent_ref="0", password="code", credential=credential)
        info = await client._share_info("1synthetic", "code", credential)
    assert [r.url.path for r in requests] == ["/share/verify", "/share/list"]
    assert requests[0].url.params["surl"] == "synthetic"
    assert requests[1].url.params["root"] == "1" and requests[1].url.params["dir"] == ""
    assert listing["items"][0]["size"] == 4796050
    assert info == {"uk": "88", "shareid": "77", "seckey": "share-access"}


async def test_password_share_verification_failure_never_lists_or_saves():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"errno": -9, "err_msg": "提取码错误"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="SOURCE_SHARE_PASSWORD_INVALID"):
            await BaiduWireClient(http).list_share(share_id="1synthetic", parent_ref="0", password="wrong", credential=CredentialPayload({"cookie": "test"}))
    assert len(requests) == 1 and requests[0].url.path == "/share/verify"


async def test_share_transfer_receipt_and_verified_account_download():
    requests = []
    folder = "/temp/isolated"
    state = {
        "principal": "user",
        "parent_id": "/temp",
        "folder_name": "isolated",
        "folder_id": folder,
        "folder_remote_id": "80",
        "share_id": "1short",
        "source_file_id": "12",
        "name": "movie.mkv",
        "size": 4,
    }

    def handle(request):
        requests.append(request)
        path = request.url.path
        if path == "/rest/2.0/membership/user/info":
            return httpx.Response(200, json={"error_code": 0, "user_info": {"uk": "user", "loginstate": 1}})
        if path == "/api/loginStatus":
            return httpx.Response(200, json={"login_info": {"bdstoken": "test-csrf"}})
        if path == "/api/create":
            return httpx.Response(200, json={"errno": 0, "fs_id": 80, "path": folder})
        if path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "owner", "shareid": "sid", "seckey": "key", "list": []}})
        if path == "/share/transfer":
            return httpx.Response(200, json={"errno": 0, "extra": {"list": [{"from_fs_id": 12, "to_fs_id": 90, "to": folder + "/movie.mkv"}]}})
        if path == "/api/list":
            return httpx.Response(
                200, json={"errno": 0, "list": [{"fs_id": 90, "server_filename": "movie.mkv", "path": folder + "/movie.mkv", "size": 4, "isdir": 0}]}
            )
        if path == "/api/filemetas" and request.url.params.get("dlink") == "0":
            return httpx.Response(200, json={"errno": 0, "info": [{"fs_id": 80, "path": folder, "isdir": 1}]})
        if path == "/api/filemetas":
            return httpx.Response(200, json={"errno": 0, "info": [{"fs_id": 90, "dlink": "https://pcs.baidu.com/file"}]})
        raise AssertionError(path)

    credential = CredentialPayload(values={"cookie": "test", "temp_dir_path": "/temp"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = BaiduWireClient(transport)
        assert await client.saved_context(credential) == {"principal": "user", "parent_id": "/temp"}
        assert await client.create_saved_folder(state, credential) == {"folder_id": folder, "folder_remote_id": "80"}
        receipt = await client.copy_shared_file(state, None, credential)
        assert receipt == {"file_id": "90", "file_path": folder + "/movie.mkv"}
        files = await client.list_saved_files(state, credential)
        assert files[0]["id"] == "90"
        assert files[0]["parent_id"] == folder
        download = await client.get_saved_download_url(state, "90", credential)
        assert download["url"] == "https://pcs.baidu.com/file"
    transfer = next(r for r in requests if r.url.path == "/share/transfer")
    assert transfer.url.params["shareid"] == "sid"
    assert transfer.url.params["from"] == "owner"
    assert parse_qs(transfer.content.decode())["path"] == [folder]


async def test_cookie_saved_download_uses_pinned_filemetas_path_contract():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/api/filemetas":
            return httpx.Response(200, json={"errno": 0, "info": [{"fs_id": 90, "dlink": "https://pcs.baidu.com/file"}]})
        return httpx.Response(200, json={"errno": 0})

    state = {"folder_id": "/temp/isolated", "name": "movie.mkv", "copy_file_id": "90"}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await BaiduWireClient(transport).get_saved_download_url(state, "90", CredentialPayload(values={"cookie": "test"}))
    assert result["url"] == "https://pcs.baidu.com/file"
    assert requests[0].url.path == "/api/filemetas"
    assert requests[0].url.params["target"] == '["/temp/isolated/movie.mkv"]'
    assert requests[0].url.params["origin"] == "dlna"
    assert requests[0].url.params["web"] == "5"


async def test_baidu_cleanup_rejects_replaced_empty_folder():
    from services.netdisk_rapid.errors import NetdiskRapidError

    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/api/filemetas":
            return httpx.Response(200, json={"errno": 0, "info": [{"fs_id": 99, "path": "/temp/isolated", "isdir": 1}]})
        return httpx.Response(200, json={"errno": 0, "list": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await BaiduWireClient(transport).delete_saved_folder(
                {"folder_id": "/temp/isolated", "folder_remote_id": "80"}, CredentialPayload(values={"cookie": "test"})
            )
    assert error.value.code == "NATIVE_TEMP_RESOURCE_NOT_OWNED"
    assert all(request.url.path != "/api/filemanager" for request in requests)


async def test_baidu_share_download_rejects_another_file_receipt():
    from services.netdisk_rapid.errors import NetdiskRapidError

    def handle(request):
        if request.url.path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "owner", "shareid": "sid", "seckey": "key", "list": []}})
        if request.url.path == "/share/tplconfig":
            return httpx.Response(200, json={"errno": 0, "data": {"sign": "sign", "timestamp": "time"}})
        return httpx.Response(200, json={"errno": 0, "list": [{"fs_id": 13, "dlink": "https://pcs.baidu.com/wrong-file"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await BaiduWireClient(transport).get_download_url(
                source={"id": "12", "share_id": "1share"}, password=None, credential=CredentialPayload(values={"cookie": "test"})
            )
    assert error.value.code == "NATIVE_SOURCE_RESPONSE_INVALID"


async def test_baidu_recovery_checks_folder_remote_identity_before_listing_copies():
    from services.netdisk_rapid.errors import NetdiskRapidError

    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/rest/2.0/membership/user/info":
            return httpx.Response(200, json={"error_code": 0, "user_info": {"uk": "user", "loginstate": 1}})
        if request.url.path == "/api/loginStatus":
            return httpx.Response(200, json={"login_info": {"bdstoken": "test-csrf"}})
        if request.url.path == "/api/filemetas":
            return httpx.Response(200, json={"errno": 0, "info": [{"fs_id": 99, "path": "/temp/isolated", "isdir": 1}]})
        return httpx.Response(200, json={"errno": 0, "list": []})

    credential = CredentialPayload(values={"cookie": "test", "temp_dir_path": "/temp"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = BaiduWireClient(transport)
        await client.saved_context(credential)
        with pytest.raises(NetdiskRapidError) as error:
            await client.list_saved_files({"folder_id": "/temp/isolated", "folder_remote_id": "80"}, credential)
    assert error.value.code == "NATIVE_TEMP_RESOURCE_NOT_OWNED"
    assert all(r.url.path != "/api/list" for r in requests)


async def test_own_share_copies_verified_original_with_account_filemanager():
    import json

    requests = []
    state = {
        "principal": "owner",
        "folder_id": "/temp/isolated",
        "folder_remote_id": "80",
        "share_id": "1short",
        "source_file_id": "12",
        "name": "movie.mkv",
        "size": 4,
    }
    original = {"fs_id": 12, "server_filename": "movie.mkv", "path": "/original/movie.mkv", "size": 4, "isdir": 0}

    def handle(request):
        requests.append(request)
        if request.url.path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "owner", "shareid": "sid", "seckey": "key", "list": [original]}})
        if request.url.path == "/api/filemetas":
            return httpx.Response(200, json={"errno": 0, "info": [original]})
        if request.url.path == "/api/filemanager":
            return httpx.Response(
                200, json={"errno": 0, "info": [{"path": original["path"], "dest": state["folder_id"], "newname": state["name"], "errno": 0}]}
            )
        return httpx.Response(200, json={"errno": -8, "show_msg": "cannot save own share"})

    credential = CredentialPayload({"cookie": "test"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = BaiduWireClient(http)
        from services.netdisk_rapid.native.providers.wire import credential_cache_key

        client._account_tokens[credential_cache_key(credential)] = "csrf"
        receipt = await client.copy_shared_file(state, None, credential)
    assert receipt == {"file_path": "/temp/isolated/movie.mkv"}
    assert not any(request.url.path == "/share/transfer" for request in requests)
    copied = next(request for request in requests if request.url.path == "/api/filemanager")
    assert copied.url.params["opera"] == "copy"
    assert copied.url.params["async"] == "0" and copied.url.params["ondup"] == "fail"
    assert json.loads(parse_qs(copied.content.decode())["filelist"][0]) == [{"path": "/original/movie.mkv", "dest": "/temp/isolated", "newname": "movie.mkv"}]


async def test_own_share_refuses_copy_when_account_file_id_changed():
    requests = []
    original = {"fs_id": 12, "server_filename": "movie.mkv", "path": "/original/movie.mkv", "size": 4, "isdir": 0}

    def handle(request):
        requests.append(request)
        if request.url.path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "owner", "shareid": "sid", "seckey": "key", "list": [original]}})
        return httpx.Response(200, json={"errno": 0, "info": [{**original, "fs_id": 99}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = BaiduWireClient(http)
        from services.netdisk_rapid.native.providers.wire import credential_cache_key

        credential = CredentialPayload({"cookie": "test"})
        client._account_tokens[credential_cache_key(credential)] = "csrf"
        with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_NOT_OWNED"):
            await client.copy_shared_file(
                {"principal": "owner", "share_id": "1short", "source_file_id": "12", "folder_id": "/temp/isolated", "name": "movie.mkv", "size": 4},
                None,
                credential,
            )
    assert not any(request.url.path in {"/share/transfer", "/api/filemanager"} for request in requests)


async def test_other_share_transfer_sends_cookie_and_decodes_sekey_once():
    requests = []
    credential = CredentialPayload({"cookie": "account=test; BDCLND=stale"})

    def handle(request):
        requests.append(request)
        if request.url.path == "/share/wxlist":
            return httpx.Response(200, json={"errno": 0, "data": {"uk": "other", "shareid": "sid", "seckey": "encoded%2Bkey%2F%3D", "list": []}})
        return httpx.Response(200, json={"errno": 0, "extra": {"list": [{"from_fs_id": 12, "to_fs_id": 90, "to": "/temp/isolated/movie.mkv"}]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = BaiduWireClient(http)
        from services.netdisk_rapid.native.providers.wire import credential_cache_key

        client._account_tokens[credential_cache_key(credential)] = "csrf"
        await client.copy_shared_file({"principal": "owner", "share_id": "1short", "source_file_id": "12", "folder_id": "/temp/isolated"}, None, credential)
    transfer = requests[-1]
    assert transfer.headers["Cookie"] == "account=test; BDCLND=encoded%2Bkey%2F%3D"
    assert transfer.url.params["sekey"] == "encoded+key/="
    assert transfer.url.params["channel"] == "chunlei"
