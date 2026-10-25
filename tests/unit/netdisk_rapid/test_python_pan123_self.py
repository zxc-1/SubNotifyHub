from __future__ import annotations

import base64
import json
from urllib.parse import urlencode

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.pan123_wire import Pan123WireClient

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("own_match", [True, False])
async def test_authenticated_source_uses_account_download_only_for_verified_original(own_match):
    requests = []
    source = {"share_id": "share", "entry_ref": "12", "name": "original.bin", "size": 4, "etag": "A" * 32, "s3key_flag": "flag"}
    wrapper = "https://web-pro2.cjjd18.com/download?" + urlencode(
        {"params": base64.b64encode(b"https://user-other-free-download-cdn.123295.com/original.bin?key=opaque").decode()}
    )

    def handle(request):
        requests.append(request)
        if request.url.path == "/api/file/list/new":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "Next": "-1",
                        "Total": 1,
                        "InfoList": [
                            {"FileId": 12 if own_match else 13, "FileName": "original.bin", "Size": 4, "Etag": "A" * 32, "S3KeyFlag": "flag", "Type": 0}
                        ],
                    },
                },
            )
        if request.url.path == "/api/file/download_info":
            return httpx.Response(200, json={"code": 0, "data": {"DownloadUrl": wrapper}})
        if request.url.path == "/b/api/share/download/info":
            return httpx.Response(200, json={"code": 5113, "message": "分享方提取流量包不足"})
        return httpx.Response(210, json={"code": 0, "data": {"redirect_url": "https://223-109-125-229-v3.pd1.cjjd19.com/original.bin?signature=opaque"}})

    credential = CredentialPayload({"access_token": "synthetic", "auth_protocol": "pan123_web"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        if own_match:
            result = await Pan123WireClient(http).get_download_url(source=source, password=None, credential=credential)
            assert result["url"].startswith("https://223-109-125-229-v3.pd1.cjjd19.com/")
            download = next(request for request in requests if request.url.path == "/api/file/download_info")
            assert json.loads(download.content) == {
                "driveId": 0,
                "etag": "A" * 32,
                "fileId": 12,
                "fileName": "original.bin",
                "s3keyFlag": "flag",
                "size": 4,
                "type": 0,
            }
            assert not any(request.url.path == "/b/api/share/download/info" for request in requests)
            final = requests[-1]
            assert final.url.host.endswith(".123295.com")
            assert not final.headers.get("Authorization") and not final.headers.get("Cookie")
        else:
            with pytest.raises(NetdiskRapidError, match="SOURCE_SHARE_TRAFFIC_EXHAUSTED"):
                await Pan123WireClient(http).get_download_url(source=source, password=None, credential=credential)
            assert not any(request.url.path == "/api/file/download_info" for request in requests)


@pytest.mark.parametrize("field,value", [("Size", 5), ("Etag", "B" * 32), ("FileName", "different.bin"), ("Type", 1)])
async def test_account_file_lookup_cannot_replace_the_selected_share_content(field, value):
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/api/file/list/new":
            row = {"FileId": 12, "FileName": "original.bin", "Size": 4, "Etag": "A" * 32, "S3KeyFlag": "flag", "Type": 0}
            return httpx.Response(200, json={"code": 0, "data": {"Next": "-1", "InfoList": [{**row, field: value}]}})
        return httpx.Response(200, json={"code": 5113, "message": "分享方提取流量包不足"})

    source = {"share_id": "share", "entry_ref": "12", "name": "original.bin", "size": 4, "etag": "A" * 32, "s3key_flag": "flag"}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="SOURCE_SHARE_TRAFFIC_EXHAUSTED"):
            await Pan123WireClient(http).get_download_url(
                source=source, password=None, credential=CredentialPayload({"access_token": "synthetic", "auth_protocol": "pan123_web"})
            )
    assert not any(request.url.path == "/api/file/download_info" for request in requests)
