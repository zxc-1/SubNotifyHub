import pytest

from services.netdisk_rapid.models import SameProviderReceiveCandidate
from services.netdisk_rapid.same_provider import Pan115ShareReceiveStrategy

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeHttpClient:
    def __init__(self, payload):
        self.payload = payload
        self.posts = []

    def post(self, url, data, headers):
        self.posts.append((url, data, headers))
        return FakeResponse(self.payload)


def candidate():
    return SameProviderReceiveCandidate("115_share", "swn123", "abcd", "snap-1", "0", "fid-1", "a.mkv", 6)


async def test_receive_strategy_posts_to_115_share_receive_without_cookie_leak_in_form():
    client = FakeHttpClient({"state": True, "errno": 0, "file_id": "target-fid"})
    strategy = Pan115ShareReceiveStrategy(cookie="UID=secret", http_client=client)

    result = await strategy.receive(candidate(), target_cid="999")

    assert result.success is True
    assert result.target_file_id == "target-fid"
    assert client.posts[0][0] == "https://webapi.115.com/share/receive"
    assert client.posts[0][1]["cid"] == "999"
    assert "UID=secret" not in repr(client.posts[0][1])
    assert client.posts[0][2]["Cookie"] == "UID=secret"


async def test_receive_strategy_returns_stable_error_on_failure():
    client = FakeHttpClient({"state": False, "errno": 401, "error": "操作过于频繁"})
    strategy = Pan115ShareReceiveStrategy(cookie="UID=secret", http_client=client)

    result = await strategy.receive(candidate(), target_cid="999")

    assert result.success is False
    assert result.error_code == "SAME_PROVIDER_RECEIVE_FAILED"
    assert "操作过于频繁" in result.error_message
