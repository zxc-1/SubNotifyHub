import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy, Pan115NormalUploadStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy, Pan115OpenUploadStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadSession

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


class FakeUploadHttpClient:
    def __init__(self, payload):
        self.posts = []
        self.payload = payload

    def post(self, url, data=None, json=None, headers=None, content=None):
        self.posts.append((url, data, json, headers, content))
        return FakeResponse(self.payload)


class FakeTokenProvider:
    async def get_access_token(self) -> str:
        return "access"

    async def refresh_access_token(self) -> str:
        return "access"


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        assert (offset, length) == (1, 3)
        return b"bcd"


def request():
    return RapidUploadRequest("a.mkv", 6, "A" * 40, "b" * 40, "0", "source-1")


def upload_request():
    return UploadFallbackRequest("source-1", "a.mkv", 6, "0")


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


async def test_normal_strategy_rejects_boolean_success_file_id_as_missing():
    client = FakeHttpClient()
    client.payloads = [{"status": 2, "reuse": True, "file_id": True}]
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"
    assert result.target_file_id is None


async def test_open_strategy_rejects_boolean_success_file_id_as_missing():
    client = FakeHttpClient()
    client.payloads = [{"status": 2, "reuse": True, "file_id": True}]
    strategy = Pan115OpenRapidStrategy(access_token="access", refresh_token="refresh", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"
    assert result.target_file_id is None


async def test_115_rapid_strategies_treat_boolean_status_as_invalid_miss_status():
    normal_client = FakeHttpClient()
    normal_client.payloads = [{"status": True, "file_id": "target-fid"}]
    open_client = FakeHttpClient()
    open_client.payloads = [{"status": True, "file_id": "target-fid"}]
    normal = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=normal_client, proof_builder=proof_builder())
    open_strategy = Pan115OpenRapidStrategy(access_token="access", refresh_token="refresh", http_client=open_client, proof_builder=proof_builder())

    normal_result = await normal.rapid_upload(request(), FakeReader())
    open_result = await open_strategy.rapid_upload(request(), FakeReader())

    assert normal_result.success is False
    assert normal_result.error_code == "TARGET_RAPID_MISS"
    assert normal_result.status_code == 0
    assert open_result.success is False
    assert open_result.error_code == "TARGET_RAPID_MISS"
    assert open_result.status_code == 0


async def test_normal_strategy_maps_http_5xx_to_retryable_upstream_failed_not_miss():
    client = FakeHttpClient()
    client.payloads = [{"_http_status": 500, "message": "internal error"}]
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"


async def test_open_strategy_maps_http_5xx_to_retryable_upstream_failed_not_miss():
    client = FakeHttpClient()
    client.payloads = [{"_http_status": 502, "message": "bad gateway"}]
    strategy = Pan115OpenRapidStrategy(access_token="access", refresh_token="refresh", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"


async def test_normal_upload_strategy_rejects_boolean_complete_file_id_as_missing():
    client = FakeUploadHttpClient({"file_id": True})
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=client)

    result = await strategy.complete_upload(UploadSession("upload-1"))

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID"
    assert result.target_file_id is None


async def test_open_upload_strategy_rejects_boolean_complete_file_id_as_missing():
    client = FakeUploadHttpClient({"file_id": True})
    strategy = Pan115OpenUploadStrategy(token_provider=FakeTokenProvider(), http_client=client)

    result = await strategy.complete_upload(UploadSession("upload-1"))

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID"
    assert result.target_file_id is None


async def test_normal_upload_strategy_rejects_boolean_begin_upload_id():
    client = FakeUploadHttpClient({"upload_id": True})
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await strategy.begin_upload(upload_request())

    assert exc_info.value.code == "UPLOAD_FALLBACK_FAILED"


async def test_open_upload_strategy_rejects_boolean_begin_upload_id():
    client = FakeUploadHttpClient({"upload_id": True})
    strategy = Pan115OpenUploadStrategy(token_provider=FakeTokenProvider(), http_client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await strategy.begin_upload(upload_request())

    assert exc_info.value.code == "UPLOAD_FALLBACK_FAILED"


async def test_upload_strategies_use_fallback_ids_when_primary_values_are_blank():
    normal_begin = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=FakeUploadHttpClient({"upload_id": "   ", "id": "fallback-up"}))
    open_begin = Pan115OpenUploadStrategy(token_provider=FakeTokenProvider(), http_client=FakeUploadHttpClient({"upload_id": "   ", "id": "fallback-up"}))
    normal_complete = Pan115NormalUploadStrategy(
        cookie="UID=secret",
        http_client=FakeUploadHttpClient({"file_id": "   ", "target_file_id": "fallback-fid"}),
    )
    open_complete = Pan115OpenUploadStrategy(
        token_provider=FakeTokenProvider(),
        http_client=FakeUploadHttpClient({"file_id": "   ", "target_file_id": "fallback-fid"}),
    )

    normal_session = await normal_begin.begin_upload(upload_request())
    open_session = await open_begin.begin_upload(upload_request())
    normal_result = await normal_complete.complete_upload(UploadSession("upload-1"))
    open_result = await open_complete.complete_upload(UploadSession("upload-1"))

    assert normal_session.upload_id == "fallback-up"
    assert open_session.upload_id == "fallback-up"
    assert normal_result.success is True
    assert normal_result.target_file_id == "fallback-fid"
    assert open_result.success is True
    assert open_result.target_file_id == "fallback-fid"


async def test_upload_strategies_treat_boolean_http_status_as_failed_chunk_response():
    normal_strategy = Pan115NormalUploadStrategy(
        cookie="UID=secret",
        http_client=FakeUploadHttpClient({"_http_status": True, "error": "chunk failed"}),
    )
    open_strategy = Pan115OpenUploadStrategy(
        token_provider=FakeTokenProvider(),
        http_client=FakeUploadHttpClient({"_http_status": True, "error": "chunk failed"}),
    )
    chunk = type("Chunk", (), {"offset": 0, "data": b"abc"})()
    session = UploadSession("upload-1")

    with pytest.raises(NetdiskRapidError) as normal_exc:
        await normal_strategy.upload_chunk(session, chunk)
    with pytest.raises(NetdiskRapidError) as open_exc:
        await open_strategy.upload_chunk(session, chunk)

    assert normal_exc.value.code == "UPLOAD_FALLBACK_FAILED"
    assert open_exc.value.code == "UPLOAD_FALLBACK_FAILED"


async def test_normal_strategy_sends_cookie_only_in_headers_not_form_or_error_message():
    client = FakeHttpClient()
    client.payloads = [{"status": 7, "reuse": False, "debug": "UID=secret-cookie"}]
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret-cookie", http_client=client, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), None)

    assert result.success is False
    assert client.posts[0][2] == {"Cookie": "UID=secret-cookie"}
    assert "UID=secret-cookie" not in repr(client.posts[0][1])
    assert "secret-cookie" not in str(result.error_message)


async def test_open_strategy_sends_bearer_only_in_headers_not_payload_or_error_message():
    client = FakeHttpClient()
    client.payloads = [{"status": 7, "reuse": False, "debug": "access-secret refresh-secret"}]
    strategy = Pan115OpenRapidStrategy(
        access_token="access-secret",
        refresh_token="refresh-secret",
        http_client=client,
        proof_builder=proof_builder(),
    )

    result = await strategy.rapid_upload(request(), None)

    assert result.success is False
    assert client.posts[0][2] == {"Authorization": "Bearer access-secret"}
    assert "access-secret" not in repr(client.posts[0][1])
    assert "refresh-secret" not in repr(client.posts[0][1])
    assert "access-secret" not in str(result.error_message)
    assert "refresh-secret" not in str(result.error_message)
