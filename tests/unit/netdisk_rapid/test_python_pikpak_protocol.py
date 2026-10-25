from __future__ import annotations

import json

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.pikpak_wire import PikPakWireClient

pytestmark = pytest.mark.asyncio


def credential(**values):
    return CredentialPayload(
        values={"access_token": "test-token", "client_id": "provided-client", "device_id": "provided-device", **values}, principal_key="account"
    )


async def test_share_api_uses_net_domain():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"files": [], "share_status": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        await PikPakWireClient(transport).list_share(share_id="share", parent_ref="root", password=None, credential=credential())
    assert requests[0].url.host == "api-drive.mypikpak.net"


async def test_anonymous_share_uses_device_captcha_without_oauth_token():
    requests = []

    def handle(request):
        requests.append(request)
        assert "Authorization" not in request.headers
        assert request.headers["X-Device-ID"] == "anonymous-device"
        assert request.headers["X-Captcha-Token"] == "anonymous-captcha"
        if request.url.path == "/drive/v1/share":
            return httpx.Response(200, json={"share_status": "OK", "pass_code_token": "password-token"})
        if request.url.path == "/drive/v1/share/detail":
            return httpx.Response(200, json={"share_status": "OK", "files": [{"id": "file", "name": "photo.heic", "size": "4", "kind": "drive#file"}]})
        return httpx.Response(200, json={"file_info": {"id": "file", "name": "photo.heic", "size": "4", "web_content_link": "https://cdn.mypikpak.com/file"}})

    material = CredentialPayload({"device_id": "anonymous-device", "captcha_token": "anonymous-captcha"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = PikPakWireClient(transport)
        listing = await client.list_share(share_id="share", parent_ref="root", password="password", credential=material)
        source = await client.resolve(task=None, share_id="share", entry_ref="file", password="password", credential=material)
        link = await client.get_download_url(source={**source, "size": 4}, password="password", credential=material)
    assert listing["items"][0]["id"] == "file"
    assert link["url"] == "https://cdn.mypikpak.com/file"
    assert all(request.url.path != "/v1/auth/token" for request in requests)


async def test_anonymous_mode_does_not_accept_incomplete_device_captcha_material():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"files": [], "share_status": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await PikPakWireClient(transport).list_share(
                share_id="share", parent_ref="root", password=None, credential=CredentialPayload({"device_id": "device"})
            )
    assert error.value.code == "NATIVE_CAPTCHA_REQUIRED"
    assert requests == []


async def test_share_root_uses_empty_parent_id_required_by_upstream():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.params["parent_id"] == "root":
            return httpx.Response(404, json={"error_code": 5, "error": "file_not_found"})
        return httpx.Response(200, json={"files": [], "share_status": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await PikPakWireClient(transport).list_share(share_id="share", parent_ref="root", password=None, credential=credential())
    assert result["items"] == []
    assert requests[0].url.params["parent_id"] == ""


@pytest.mark.parametrize("persistent", [False, True])
async def test_expired_captcha_refreshes_with_provided_materials_once(persistent):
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
        return httpx.Response(200, json={"files": [], "share_status": "OK"})

    supplied = credential(
        captcha_token="old-captcha",
        captcha_sign="1.user-supplied-sign",
        captcha_timestamp="1760000000000",
        client_version="provided-version",
        package_name="mypikpak.com",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = PikPakWireClient(transport)
        if persistent:
            with pytest.raises(NetdiskRapidError) as error:
                await client.list_share(share_id="share", parent_ref="root", password=None, credential=supplied)
            assert error.value.code == "NATIVE_CAPTCHA_REQUIRED"
        else:
            await client.list_share(share_id="share", parent_ref="root", password=None, credential=supplied)
    assert len(requests) == 3
    body = json.loads(requests[1].content)
    assert body == {
        "action": "GET:/drive/v1/share/detail",
        "client_id": "provided-client",
        "device_id": "provided-device",
        "captcha_token": "old-captcha",
        "meta": {
            "captcha_sign": "1.user-supplied-sign",
            "timestamp": "1760000000000",
            "client_version": "provided-version",
            "package_name": "mypikpak.com",
            "user_id": "account",
        },
    }
    assert requests[2].headers["X-Captcha-Token"] == "new-captcha"
    assert requests[1].headers["X-Device-ID"] == body["device_id"]
    assert requests[1].headers["X-Client-ID"] == body["client_id"]


@pytest.mark.parametrize("persistent", [False, True])
async def test_expired_share_password_token_is_reacquired_once(persistent):
    requests = []
    token_count = 0
    details = 0

    def handle(request):
        nonlocal token_count, details
        requests.append(request)
        if request.url.path == "/drive/v1/share":
            token_count += 1
            return httpx.Response(200, json={"pass_code_token": f"pass-{token_count}"})
        details += 1
        if details == 1 or persistent:
            return httpx.Response(200, json={"share_status": "PASS_CODE_ERROR"})
        return httpx.Response(200, json={"share_status": "OK", "files": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = PikPakWireClient(transport)
        if persistent:
            with pytest.raises(NetdiskRapidError) as error:
                await client.list_share(share_id="share", parent_ref="root", password="secret", credential=credential())
            assert error.value.code == "NATIVE_AUTH_REQUIRED"
        else:
            await client.list_share(share_id="share", parent_ref="root", password="secret", credential=credential())
    assert token_count == 2
    assert details == 2
    assert requests[-1].url.params["pass_code_token"] == "pass-2"


async def test_transcoded_media_cannot_be_used_as_original_bytes():
    def handle(request):
        return httpx.Response(200, json={"file_info": {"medias": [{"link": {"url": "https://cdn.mypikpak.com/transcoded.mp4"}}]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await PikPakWireClient(transport).get_download_url(source={"share_id": "share", "file_id": "file"}, password=None, credential=credential())
    assert error.value.code == "NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE"


async def test_original_web_content_link_is_preferred():
    original = "https://cdn.mypikpak.com/original.bin"

    def handle(request):
        return httpx.Response(
            200,
            json={
                "file_info": {"id": "file", "size": 4, "web_content_link": original, "medias": [{"link": {"url": "https://cdn.mypikpak.com/transcoded.mp4"}}]}
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        result = await PikPakWireClient(transport).get_download_url(
            source={"share_id": "share", "file_id": "file", "size": 4}, password=None, credential=credential()
        )
    assert result["url"] == original
    assert not any(key.lower() in {"authorization", "cookie", "x-captcha-token"} for key in result["headers"])


async def test_resolve_then_content_accepts_upstream_numeric_string_size():
    from services.netdisk_rapid.native.providers.pikpak import PikPakNativeSourceProvider
    from tests.unit.netdisk_rapid.aliyun_saved_fixture import task

    def handle(request):
        return httpx.Response(
            200, json={"file_info": {"id": "source-file", "name": "photo.heic", "size": "4", "web_content_link": "https://cdn.mypikpak.com/photo.heic"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        provider = PikPakNativeSourceProvider(http_client=transport)
        source = await provider.resolve(task(provider="pikpak_share"), credential(), None)
        assert source.size == 4
        content = await provider.refresh_content(source, credential(), None)
    assert content.size == 4


async def test_file_metadata_cannot_bypass_original_link_resolution():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "file_info": {
                    "id": "file",
                    "name": "original.bin",
                    "size": 4,
                    "url": "https://cdn.mypikpak.com/transcoded.mp4",
                    "medias": [{"link": {"url": "https://cdn.mypikpak.com/transcoded.mp4"}}],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = PikPakWireClient(transport)
        raw = await client.resolve(task=None, share_id="share", entry_ref="file", password=None, credential=credential())
        assert "url" not in raw
        assert "medias" not in raw


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_http_failure_is_rejected_even_with_success_shaped_json(status):
    def handle(request):
        return httpx.Response(status, json={"files": [], "share_status": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError):
            await PikPakWireClient(transport).list_share(share_id="share", parent_ref="root", password=None, credential=credential())


async def test_missing_captcha_material_stops_before_init():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(400, json={"error_code": 9})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await PikPakWireClient(transport).list_share(share_id="share", parent_ref="root", password=None, credential=credential())
    assert error.value.code == "NATIVE_CAPTCHA_REQUIRED"
    assert len(requests) == 1


@pytest.mark.parametrize("info", [{"id": "other", "size": 4}, {"id": "file", "size": 3}, {"id": "file"}])
async def test_download_rejects_changed_file_identity_or_size(info):
    def handle(request):
        return httpx.Response(200, json={"file_info": {**info, "web_content_link": "https://cdn.mypikpak.com/original.bin"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await PikPakWireClient(transport).get_download_url(
                source={"share_id": "share", "file_id": "file", "size": 4}, password=None, credential=credential()
            )
    assert error.value.code == "NATIVE_SOURCE_RESPONSE_INVALID"
