from __future__ import annotations

import base64
from urllib.parse import urlencode

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.pan123_wire import Pan123WireClient

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("next_value", ["0", "99", None])
async def test_pagination_increments_page_until_empty_or_minus_one(next_value):
    pages = []

    def handle(request):
        page = int(request.url.params["Page"])
        pages.append(page)
        items = [{"FileId": page, "FileName": f"{page}.bin", "Type": 0, "Size": 1}] if page < 3 else []
        return httpx.Response(200, json={"code": 0, "data": {"InfoList": items, "Next": next_value}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = Pan123WireClient(transport)
        first = await client.list_share(share_id="share", parent_ref="0", password=None, credential=None)
        assert first["next_cursor"] == "2"
        second = await client.list_share(share_id="share", parent_ref="0", password=None, credential=None, cursor=first["next_cursor"])
        assert second["next_cursor"] == "3"
        third = await client.list_share(share_id="share", parent_ref="0", password=None, credential=None, cursor=second["next_cursor"])
        assert third["next_cursor"] is None
    assert pages == [1, 2, 3]


@pytest.mark.parametrize("status", [302, 200])
async def test_download_resolves_decoded_params_without_forwarding_account_headers(status):
    requests = []
    resolver_url = "https://download.123pan.com/resolve?key=opaque"
    wrapper = "https://yun.123pan.com/download?" + urlencode({"params": base64.b64encode(resolver_url.encode()).decode()})
    final_url = "https://cdn.123189.com/original.bin?signature=opaque"

    def handle(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"DownloadURL": wrapper}})
        if status == 302:
            return httpx.Response(302, headers={"Location": final_url})
        return httpx.Response(200, json={"data": {"redirect_url": final_url}})

    credential = CredentialPayload(values={"credential_protocol": "pan123_web", "access_token": "test-account-token"}, principal_key="account")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await Pan123WireClient(transport).get_download_url(
            source={"share_id": "share", "file_id": "file", "size": 1}, password=None, credential=credential
        )
    assert result["url"] == final_url
    assert str(requests[1].url) == resolver_url
    assert "authorization" not in requests[1].headers
    assert "cookie" not in requests[1].headers
    assert not any(key.lower() in {"authorization", "cookie"} for key in result["headers"])


@pytest.mark.parametrize("stage", ["decoded", "redirect"])
async def test_download_rejects_untrusted_resolver_or_redirect(stage):
    requests = []
    bad = "https://attacker.example/file"
    resolver = bad if stage == "decoded" else "https://download.123pan.com/resolve"
    wrapper = "https://yun.123pan.com/download?" + urlencode({"params": base64.b64encode(resolver.encode()).decode()})

    def handle(request):
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"DownloadURL": wrapper}})
        return httpx.Response(302, headers={"Location": bad})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await Pan123WireClient(transport).get_download_url(source={"share_id": "share", "file_id": "file"}, password=None, credential=None)
    assert error.value.code == "NATIVE_DOWNLOAD_HOST_REJECTED"
    assert len(requests) == (1 if stage == "decoded" else 2)


async def test_registered_auth_protocol_is_accepted_for_web_listing():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"InfoList": [], "Next": "-1"}})

    credential = CredentialPayload(values={"auth_protocol": "pan123_web", "access_token": "web-token"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        await Pan123WireClient(transport).list_share(share_id="share", parent_ref="0", password=None, credential=credential)
    assert requests[0].headers["Authorization"] == "Bearer web-token"


async def test_anonymous_download_uses_public_origin_and_preserves_filename():
    requests = []

    def handle(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": {"redirect_url": "https://cdn.123pan.cn/original.bin"}})
        return httpx.Response(200, json={"code": 0, "data": {"DownloadURL": "https://cdn.123pan.cn/original.bin"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await Pan123WireClient(transport).get_download_url(
            source={"share_id": "share", "file_id": "12", "name": "original.bin", "size": 4}, password="code", credential=None
        )
    assert result["url"] == "https://cdn.123pan.cn/original.bin"
    assert requests[0].url.host == "www.123pan.cn"
    assert requests[0].headers["platform"] == "android"
    assert requests[0].headers["app-version"] == "43"
    assert "authorization" not in requests[0].headers and "cookie" not in requests[0].headers
    import json

    assert json.loads(requests[0].content)["FileName"] == "original.bin"
    assert json.loads(requests[0].content)["driveId"] == "0"


async def test_share_traffic_exhaustion_is_explicit_and_never_retries_with_account():
    from services.netdisk_rapid.errors import NetdiskRapidError

    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 5112, "message": "提取流量不足"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError, match="SOURCE_SHARE_TRAFFIC_EXHAUSTED"):
            await Pan123WireClient(transport).get_download_url(source={"share_id": "share", "file_id": "12"}, password=None, credential=None)
    assert len(requests) == 1


async def test_code_5112_login_message_is_not_misreported_as_traffic_exhaustion():
    def handle(request):
        return httpx.Response(200, json={"code": 5112, "message": "您需要注册登录或付费后下载"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="NATIVE_DOWNLOAD_LOGIN_REQUIRED"):
            await Pan123WireClient(http).get_download_url(source={"share_id": "share", "file_id": "12"}, password=None, credential=None)


@pytest.mark.parametrize("url", ["https://download.123pan.com:8443/file", "https://user:pass@download.123pan.com/file"])
async def test_download_rejects_nonstandard_port_or_url_credentials_before_resolution(url):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"DownloadURL": url}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await Pan123WireClient(transport).get_download_url(source={"share_id": "share", "file_id": "file"}, password=None, credential=None)
    assert error.value.code == "NATIVE_DOWNLOAD_HOST_REJECTED"
    assert len(requests) == 1


async def test_authenticated_share_5113_is_explicit_traffic_limit_without_retry():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 5113, "message": "分享方提取流量包不足"})

    from domain.netdisk_connections.models import CredentialPayload

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(NetdiskRapidError, match="SOURCE_SHARE_TRAFFIC_EXHAUSTED"):
            await Pan123WireClient(http).get_download_url(
                source={"share_id": "share", "file_id": "12"},
                password=None,
                credential=CredentialPayload({"access_token": "synthetic", "auth_protocol": "pan123_web"}),
            )
    assert len(requests) == 1
