from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.providers.guangya_wire import GuangyaWireClient

pytestmark = pytest.mark.asyncio


async def test_expired_guangya_identity_requires_reauthorization_without_staging():
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url.path == "/v1/user/me"
        return httpx.Response(401, json={"error": "invalid_token", "error_code": 16})

    credential = CredentialPayload({"access_token": "expired", "device_id": "synthetic-device", "temp_dir_id": "isolated"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        with pytest.raises(NetdiskRapidError) as error:
            await GuangyaWireClient(transport).stage_download(
                source={"id": "original", "name": "a.bin", "size": 3, "share_id": "share", "share_access_token": "token"},
                password=None,
                credential=credential,
            )
    assert error.value.code == "NATIVE_AUTH_REQUIRED"
    assert len(requests) == 1


async def test_guangya_verifies_real_user_before_staging_without_bound_principal():
    calls = []

    class Client(GuangyaWireClient):
        async def _share_owner(self, share_id, credential):
            return "someone-else"

    payloads = {
        "https://account.guangyapan.com/v1/user/me": {"sub": "actual-user"},
        Client.restore_share_url: {"code": 0, "data": {"fileId": "saved"}},
    }

    async def post(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, json=lambda: payloads[url])

    async def get(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=200, json=lambda: payloads[url])

    client = Client(SimpleNamespace(post=post, get=get))
    credential = CredentialPayload({"access_token": "synthetic", "device_id": "synthetic-device", "temp_dir_id": "isolated"})

    # Only the verified identity step is under test; downstream source verification is isolated.
    async def verified(source, file_id, parent_id, credential, **kwargs):
        assert credential.principal_key == "actual-user"
        return file_id

    client._verify_staged_file = verified
    result = await client.stage_download(
        source={"id": "original", "name": "a.bin", "size": 3, "share_id": "share", "share_access_token": "token"}, password=None, credential=credential
    )
    assert result["file_id"] == "saved"
    assert calls[0] == "https://account.guangyapan.com/v1/user/me"


async def test_guangya_expired_share_token_is_refreshed_once():
    calls = []
    tokens = iter(["expired", "fresh"])
    responses = iter([{"code": 401, "msg": "invalid accessToken"}, {"code": 0, "data": {"list": [], "hasMore": False}}])

    async def post(url, **kwargs):
        calls.append((url, kwargs))
        if url == GuangyaWireClient.share_access_token_url:
            payload = {"code": 0, "data": {"accessToken": next(tokens)}}
        else:
            payload = next(responses)
        return SimpleNamespace(status_code=200, json=lambda: payload)

    client = GuangyaWireClient(SimpleNamespace(post=post))
    result = await client.list_share(share_id="share", parent_ref="0", password=None, credential=None)
    assert result["items"] == []
    pages = [kwargs for url, kwargs in calls if url == client.share_list_url]
    assert [item["json"]["accessToken"] for item in pages] == ["expired", "fresh"]


DOWNLOAD = {"code": 0, "msg": "success", "data": {"signedURL": "https://dl.guangyapan.com/file"}}
STAGED = {"entry_ref": "staged"}


def _refresh_route(requests, refresh_response):
    def handle(request):
        requests.append(request)
        if request.url.path == "/v1/auth/token":
            return refresh_response
        if request.headers.get("Authorization") == "Bearer fresh":
            return httpx.Response(200, json=DOWNLOAD)
        return httpx.Response(401, json={"code": 117, "msg": "无效token"})

    return handle


async def test_expired_guangya_access_token_is_refreshed_once_and_rotation_is_pending():
    requests = []
    refreshed = httpx.Response(200, json={"access_token": "fresh", "refresh_token": "rotated", "expires_in": 7200})
    credential = CredentialPayload({"access_token": "expired", "refresh_token": "saved-refresh", "device_id": "device-1"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(_refresh_route(requests, refreshed))) as transport:
        client = GuangyaWireClient(transport)
        result = await client.get_download_url(source=STAGED, password=None, credential=credential)
    assert result["url"] == "https://dl.guangyapan.com/file"
    assert [request.url.path for request in requests] == ["/userres/v1/get_res_download_url", "/v1/auth/token", "/userres/v1/get_res_download_url"]
    refresh_body = {"client_id": GuangyaWireClient.client_id_default, "grant_type": "refresh_token", "refresh_token": "saved-refresh"}
    assert json.loads(requests[1].content) == refresh_body
    assert requests[1].headers["X-Device-Id"] == "device-1"
    pending = client.pending_credential_update(credential)
    assert pending is not None
    assert (pending.values["access_token"], pending.values["refresh_token"]) == ("fresh", "rotated")


@pytest.mark.parametrize("status_code", [200, 400])
async def test_rejected_guangya_refresh_requires_reauthorization_without_retry(status_code):
    requests = []
    rejected = httpx.Response(status_code, json={"error": "invalid_grant", "error_code": 4126})
    credential = CredentialPayload({"access_token": "expired", "refresh_token": "revoked", "device_id": "device-1"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(_refresh_route(requests, rejected))) as transport:
        client = GuangyaWireClient(transport)
        with pytest.raises(NetdiskRapidError) as error:
            await client.get_download_url(source=STAGED, password=None, credential=credential)
    assert error.value.code == "NATIVE_AUTH_REQUIRED"
    assert [request.url.path for request in requests] == ["/userres/v1/get_res_download_url", "/v1/auth/token"]
    assert client.pending_credential_update(credential) is None


async def test_concurrent_guangya_rejections_share_one_refresh():
    requests = []
    rejected = []
    both_rejected = asyncio.Event()

    async def handle(request):
        requests.append(request)
        if request.url.path == "/v1/auth/token":
            return httpx.Response(200, json={"access_token": "fresh", "refresh_token": "rotated"})
        if request.headers.get("Authorization") == "Bearer fresh":
            return httpx.Response(200, json=DOWNLOAD)
        rejected.append(request)
        if len(rejected) == 2:
            both_rejected.set()
        await asyncio.wait_for(both_rejected.wait(), timeout=5)
        return httpx.Response(401, json={"code": 117, "msg": "无效token"})

    credential = CredentialPayload({"access_token": "expired", "refresh_token": "saved-refresh", "device_id": "device-1"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as transport:
        client = GuangyaWireClient(transport)
        results = await asyncio.gather(*(client.get_download_url(source=STAGED, password=None, credential=credential) for _ in range(2)))
    assert [result["url"] for result in results] == ["https://dl.guangyapan.com/file"] * 2
    assert [request.url.path for request in requests].count("/v1/auth/token") == 1


async def test_guangya_refresh_only_credential_persists_first_rotation():
    requests = []
    refreshed = httpx.Response(200, json={"access_token": "fresh", "refresh_token": "rotated"})
    credential = CredentialPayload({"refresh_token": "saved-refresh", "device_id": "device-1"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(_refresh_route(requests, refreshed))) as transport:
        client = GuangyaWireClient(transport)
        await client.get_download_url(source=STAGED, password=None, credential=credential)
    assert [request.url.path for request in requests] == ["/v1/auth/token", "/userres/v1/get_res_download_url"]
    pending = client.pending_credential_update(credential)
    assert pending is not None
    assert (pending.values["access_token"], pending.values["refresh_token"]) == ("fresh", "rotated")
