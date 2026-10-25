from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.models import DetectedShare
from services.netdisk_rapid.native.providers.baidu import BaiduNativeSourceProvider
from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider
from services.netdisk_rapid.native.providers.guangya import GuangyaNativeSourceProvider
from services.netdisk_rapid.native.providers.thunder import ThunderNativeSourceProvider

pytestmark = pytest.mark.asyncio


class Response:
    def __init__(self, payload: object, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.headers: dict[str, str] = {}

    def json(self) -> object:
        return self.payload


class RecordingTransport:
    def __init__(self, responses: list[Response]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, object]]] = []

    async def get(self, url: str, **kwargs: object) -> Response:
        self.calls.append(("GET", url, kwargs))
        return self.responses.pop(0)

    async def post(self, url: str, **kwargs: object) -> Response:
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)

    async def patch(self, url: str, **kwargs: object) -> Response:
        self.calls.append(("PATCH", url, kwargs))
        return self.responses.pop(0)


class _Lease:
    def __init__(self, credential: CredentialPayload) -> None:
        self.credential = credential

    async def __aenter__(self) -> CredentialPayload:
        return self.credential

    async def __aexit__(self, *args: object) -> None:
        return None


def _share(provider: str) -> DetectedShare:
    return DetectedShare(provider, "share-1", None, f"https://sandbox.invalid/{provider}/share-1", "high")


def _credential(provider: str) -> CredentialPayload:
    if provider == "thunder":
        return CredentialPayload(
            values={
                "access_token": "access-1",
                "device_id": "device-1",
                "client_id": "client-1",
                "client_version": "1.0",
                "captcha_token": "captcha-1",
                "temp_dir_id": "temp-dir-1",
            }
        )
    if provider == "guangya":
        return CredentialPayload(values={"access_token": "access-1", "device_id": "device-1", "temp_dir_id": "temp-dir-1"}, principal_key="account-1")
    if provider in {"baidu", "cloud189"}:
        return CredentialPayload(values={"cookie": "COOKIE=account-1"})
    return CredentialPayload(values={"access_token": "access-1"})


async def test_baidu_uses_share_list_signature_and_share_download_contract() -> None:
    transport = RecordingTransport(
        [
            Response({"errno": 0, "randsk": "share-seckey"}),
            Response(
                {
                    "errno": 0,
                    "list": [{"fs_id": 7, "server_filename": "movie.mkv", "isdir": 0, "size": "4", "path": "/movie.mkv"}],
                    "uk": 11,
                    "share_id": 22,
                    "cur_total": 1,
                }
            ),
            Response({"errno": 0, "data": {"timestamp": 123, "sign": "download-sign"}}),
            Response({"errno": 0, "list": [{"dlink": "https://d.pcs.baidu.com/rest/2.0/pcs/file?x=1"}]}),
        ]
    )
    provider = BaiduNativeSourceProvider(http_client=transport)
    provider.credential_resolver = SimpleNamespace(get_default_credential=lambda provider_id, *, capability: _Lease(_credential(provider_id)))

    listing = await provider.list_share(_share("baidu_share"), parent_ref=None, access_secret=ShareAccessSecret(password="pw-1"))
    result = await (await provider._client()).get_download_url(
        source={"entry_ref": "7", "share_id": "share-1"}, password="pw-1", credential=_credential("baidu")
    )

    assert listing.entries[0].ref == "7"
    assert transport.calls[0][0:2] == ("POST", "https://pan.baidu.com/share/verify")
    assert transport.calls[0][2]["params"]["surl"] == "share-1"
    assert transport.calls[0][2]["data"]["pwd"] == "pw-1"
    assert transport.calls[1][0:2] == ("GET", "https://pan.baidu.com/share/list")
    assert transport.calls[1][2]["params"]["shorturl"] == "share-1"
    assert transport.calls[1][2]["headers"]["Cookie"] == "COOKIE=account-1; BDCLND=share-seckey"
    assert transport.calls[2][0:2] == ("GET", "https://pan.baidu.com/share/tplconfig")
    assert transport.calls[3][0:2] == ("POST", "https://pan.baidu.com/api/sharedownload")
    assert result["url"].startswith("https://d.pcs.baidu.com/")
    assert listing.entries[0].size == 4
    assert transport.calls[0][2]["headers"]["User-Agent"] == "Mozilla/5.0"
    assert transport.calls[2][2]["headers"]["User-Agent"] == "netdisk"
    assert transport.calls[3][2]["params"]["clienttype"] == "0"
    assert transport.calls[3][2]["headers"]["User-Agent"] == "Mozilla/5.0"
    assert transport.calls[3][2]["headers"]["Referer"] == "https://pan.baidu.com/s/share-1"
    assert transport.calls[3][2]["data"]["primaryid"] == "22"
    assert json.loads(transport.calls[3][2]["data"]["extra"]) == {"sekey": "share-seckey"}
    assert len(transport.calls) == 4
    assert result["headers"] == {"User-Agent": "netdisk"}


async def test_cloud189_uses_share_directory_and_cookie_download_contract() -> None:
    transport = RecordingTransport(
        [
            Response({"fileId": "root-file", "shareMode": 3, "shareId": 99, "isFolder": True}),
            Response(
                {
                    "res_code": 0,
                    "fileListAO": {"count": 1, "folderList": [], "fileList": [{"id": 9, "name": "movie.mkv", "size": 4, "lastOpTime": "2024-01-01 00:00:00"}]},
                }
            ),
            Response({"normal": {"url": "https://dlink.cloud.189.cn/file"}}),
            Response({}, status_code=302),
        ]
    )
    transport.responses[-1].headers["Location"] = "https://download.189.cn/original-file"
    provider = Cloud189NativeSourceProvider(http_client=transport)
    provider.credential_resolver = SimpleNamespace(get_default_credential=lambda provider_id, *, capability: _Lease(_credential(provider_id)))

    listing = await provider.list_share(_share("189_share"), parent_ref=None, access_secret=ShareAccessSecret(password="pw"))
    result = await (await provider._client()).get_download_url(
        source={"entry_ref": "9", "share_id": "share-1"}, password="pw", credential=_credential("cloud189")
    )

    assert listing.entries[0].ref == "9"
    assert transport.calls[0][0:2] == ("GET", "https://cloud.189.cn/api/open/share/getShareInfoByCodeV2.action")
    assert transport.calls[1][0:2] == ("GET", "https://cloud.189.cn/api/open/share/listShareDir.action")
    assert transport.calls[1][2]["params"]["shareId"] == "99"
    assert transport.calls[2][0:2] == ("GET", "https://cloud.189.cn/api/portal/getNewVlcVideoPlayUrl.action")
    assert transport.calls[2][2]["params"] == {"shareId": "99", "fileId": "9", "dt": "1", "type": "4"}
    assert transport.calls[2][2]["headers"]["Cookie"] == "COOKIE=account-1"
    assert result["url"] == "https://download.189.cn/original-file"
    assert transport.calls[3][0:2] == ("GET", "https://dlink.cloud.189.cn/file")
    assert "Cookie" not in transport.calls[3][2]["headers"]


async def test_thunder_uses_share_tree_restore_account_download_and_trash_contract() -> None:
    transport = RecordingTransport(
        [
            Response(
                {
                    "pass_code_token": "share-token-1",
                    "files": [{"kind": "drive#file", "id": "f-1", "name": "movie.mkv", "size": "4"}],
                }
            ),
            Response({"params": {"trace_file_ids": json.dumps({"f-1": "saved-1"})}}),
            Response({"id": "saved-1", "web_content_link": "https://download.xunlei.com/saved-1"}),
            Response({}),
        ]
    )
    provider = ThunderNativeSourceProvider(http_client=transport)
    provider.credential_resolver = SimpleNamespace(get_default_credential=lambda provider_id, *, capability: _Lease(_credential(provider_id)))

    listing = await provider.list_share(_share("thunder_share"), parent_ref=None, access_secret=None)
    client = await provider._client()
    staged = await client.copy_shared_file(
        {"source_file_id": "f-1", "share_id": "share-1", "folder_id": "isolated-task-folder", "ancestor_ids": []}, None, _credential("thunder")
    )
    download = await client.get_download_url(source={"entry_ref": "saved-1"}, password=None, credential=_credential("thunder"))
    await client.delete_temp_resource(file_id="saved-1", credential=_credential("thunder"))

    assert listing.entries[0].ref == "f-1"
    assert staged == {"file_id": "saved-1"}
    assert download["url"] == "https://download.xunlei.com/saved-1"
    assert transport.calls[0][0:2] == ("GET", "https://x-api-pan.xunlei.com/drive/v1/share")
    assert transport.calls[0][2]["params"]["share_id"] == "share-1"
    assert transport.calls[1][0:2] == ("POST", "https://x-api-pan.xunlei.com/drive/v1/share/restore")
    assert transport.calls[1][2]["json"]["parent_id"] == "isolated-task-folder"
    assert transport.calls[1][2]["json"]["pass_code_token"] == "share-token-1"
    assert transport.calls[2][0:2] == ("GET", "https://x-api-pan.xunlei.com/drive/v1/files/saved-1")
    assert transport.calls[3][0:2] == ("PATCH", "https://x-api-pan.xunlei.com/drive/v1/files/saved-1/trash")


async def test_guangya_uses_share_token_restore_task_account_download_and_delete_contract() -> None:
    transport = RecordingTransport(
        [
            Response({"code": 0, "msg": "success", "data": {"accessToken": "share-access-1"}}),
            Response(
                {
                    "code": 0,
                    "msg": "success",
                    "data": {
                        "total": 1,
                        "cursor": 0,
                        "list": [{"fileId": "f-1", "fileName": "movie.mkv", "fileSize": 4, "resType": 1}],
                    },
                }
            ),
            Response({"msg": "success", "data": {"userId": "other-account"}}),
            Response({"code": 0, "msg": "success", "data": {"taskId": "restore-task-1"}}),
            Response({"code": 0, "msg": "success", "data": {"status": 2}}),
            Response({"code": 0, "msg": "success", "data": {"fileId": "saved-1"}}),
            Response({"code": 0, "msg": "success", "data": {"signedURL": "https://download.guangyapan.com/saved-1"}}),
            Response({"code": 0, "msg": "success", "data": {}}),
        ]
    )
    provider = GuangyaNativeSourceProvider(http_client=transport)

    # The lifecycle adapter obtains a credential lease in production; inject the
    # same shape here so the wire headers are observable in the contract.
    provider.credential_resolver = SimpleNamespace(get_default_credential=lambda provider_id, *, capability: _Lease(_credential(provider_id)))
    listing = await provider.list_share(_share("guangya_share"), parent_ref=None, access_secret=None)
    client = await provider._client()
    staged = await client.stage_download(source={"id": "f-1", "share_id": "share-1"}, password=None, credential=_credential("guangya"))
    result = await client.get_download_url(source={"entry_ref": "saved-1"}, password=None, credential=_credential("guangya"))
    await client.delete_temp_resource(file_id="saved-1", credential=_credential("guangya"))

    assert listing.entries[0].ref == "f-1"
    assert staged == {"file_id": "saved-1"}
    assert transport.calls[0][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/get_share_access_token")
    assert transport.calls[0][2]["json"] == {"shareId": "share-1", "code": ""}
    assert transport.calls[1][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/get_share_page_files_list")
    assert transport.calls[1][2]["json"]["accessToken"] == "share-access-1"
    assert transport.calls[2][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/get_share_summary")
    assert "Authorization" not in transport.calls[2][2]["headers"]
    assert transport.calls[3][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/restore_share")
    assert transport.calls[3][2]["json"] == {"accessToken": "share-access-1", "fileIds": ["f-1"], "parentId": "temp-dir-1"}
    assert transport.calls[4][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/get_task_status")
    assert transport.calls[5][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/file/get_info_by_task_id")
    assert transport.calls[6][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/get_res_download_url")
    assert transport.calls[7][0:2] == ("POST", "https://api.guangyapan.com/userres/v1/file/delete_file")
    assert result["url"] == "https://download.guangyapan.com/saved-1"
