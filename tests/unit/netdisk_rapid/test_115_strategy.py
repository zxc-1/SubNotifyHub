import pytest

from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeHttpClient:
    def __init__(self):
        self.posts = []
        self.payloads = [
            {"status": 7, "reuse": False, "sign_key": "k", "sign_check": "bytes=1-3"},
            {"status": 2, "reuse": True, "file_id": "target-fid"},
        ]

    def post(self, url, data, headers):
        self.posts.append((url, data, headers))
        return FakeResponse(self.payloads.pop(0))


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        assert (offset, length) == (1, 3)
        return b"bcd"


def request():
    return RapidUploadRequest("a.mkv", 6, "A" * 40, "b" * 40, "0", "source-1")


def proof_builder():
    return ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver())


async def test_normal_strategy_builds_form_and_retries_sign_check():
    client = FakeHttpClient()
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert client.posts[0][1]["fileid"] == "A" * 40
    assert client.posts[0][1]["preid"] == "b" * 40
    assert client.posts[1][1]["sign_key"] == "k"
    assert client.posts[1][1]["sign_val"] == "924f61661a3472da74307a35f2c8d22e07e84a4d"
    assert "UID=secret" not in repr(client.posts[1][1])


async def test_open_strategy_builds_payload_and_retries_sign_check():
    client = FakeHttpClient()
    strategy = Pan115OpenRapidStrategy(access_token="access", refresh_token="refresh", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert client.posts[0][1]["file_name"] == "a.mkv"
    assert client.posts[1][1]["sign_key"] == "k"


async def test_normal_strategy_treats_second_status_2_as_success_without_reuse_flag():
    client = FakeHttpClient()
    client.payloads = [
        {"status": 7, "sign_key": "k", "sign_check": "bytes=1-3"},
        {"status": 2, "file_id": "target-fid"},
    ]
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert result.target_file_id == "target-fid"


async def test_open_strategy_treats_second_status_2_as_success_without_reuse_flag():
    client = FakeHttpClient()
    client.payloads = [
        {"status": 7, "sign_key": "k", "sign_check": "bytes=1-3"},
        {"status": 2, "file_id": "target-fid"},
    ]
    strategy = Pan115OpenRapidStrategy(access_token="access", refresh_token="refresh", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert result.target_file_id == "target-fid"
