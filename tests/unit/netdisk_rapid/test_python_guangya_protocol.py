from __future__ import annotations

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
