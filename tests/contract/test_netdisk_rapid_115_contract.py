from __future__ import annotations

import pytest

from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class FakeHttpClient:
    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.posts = []

    def post(self, url, data=None, json=None, headers=None):
        self.posts.append((url, data if data is not None else json, headers or {}))
        payload = self.responses.pop(0)
        if isinstance(payload, tuple):
            body, status_code = payload
            return FakeResponse(body, status_code)
        return FakeResponse(payload)


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


class FakeTokenProvider:
    def __init__(self) -> None:
        self.access = "access-1"
        self.refresh_count = 0

    async def get_access_token(self) -> str:
        return self.access

    async def refresh_access_token(self) -> str:
        self.refresh_count += 1
        self.access = "access-2"
        return self.access


def request() -> RapidUploadRequest:
    return RapidUploadRequest("a.mkv", 6, "a" * 40, "b" * 40, "0", "source-1")


def proof_builder() -> ProofBuilder:
    return ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver())


async def test_normal_auth_failure_maps_to_stable_code_and_sanitizes_cookie() -> None:
    http = FakeHttpClient([{"state": False, "errno": 401, "error": "bad UID=secret"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_AUTH_FAILED"
    assert "secret" not in result.error_message
    assert http.posts[0][2] == {"Cookie": "UID=secret"}
    assert "UID=secret" not in repr(http.posts[0][1])


async def test_normal_sign_check_without_range_is_not_upload_fallback_miss() -> None:
    http = FakeHttpClient([{"status": 7, "sign_key": "k", "sign_check": "bytes=1-3"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE"


async def test_open_strategy_refreshes_access_token_once_on_401() -> None:
    http = FakeHttpClient([({"code": 401, "message": "expired access-1"}, 401), {"status": 2, "file_id": "fid"}])
    provider = FakeTokenProvider()
    strategy = Pan115OpenRapidStrategy(token_provider=provider, http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert provider.refresh_count == 1
    assert http.posts[0][2] == {"Authorization": "Bearer access-1"}
    assert http.posts[1][2] == {"Authorization": "Bearer access-2"}


async def test_open_strategy_refreshes_access_token_once_when_status_code_is_boolean_true_and_body_reports_401() -> None:
    http = FakeHttpClient([({"code": 401, "message": "expired access-1"}, True), {"status": 2, "file_id": "fid"}])
    provider = FakeTokenProvider()
    strategy = Pan115OpenRapidStrategy(token_provider=provider, http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert provider.refresh_count == 1
    assert http.posts[0][2] == {"Authorization": "Bearer access-1"}
    assert http.posts[1][2] == {"Authorization": "Bearer access-2"}


async def test_open_strategy_refresh_failure_maps_auth_and_redacts_tokens() -> None:
    class FailingTokenProvider(FakeTokenProvider):
        async def refresh_access_token(self) -> str:
            raise RuntimeError("refresh-secret failed")

    http = FakeHttpClient([({"code": 401, "message": "expired access-1 refresh-secret"}, 401)])
    strategy = Pan115OpenRapidStrategy(token_provider=FailingTokenProvider(), http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_AUTH_FAILED"
    assert "access-1" not in result.error_message
    assert "refresh-secret" not in result.error_message


class MethodOnlyTokenProvider:
    async def get_access_token(self) -> str:
        return "plainsecret"

    async def refresh_access_token(self) -> str:
        return "plainsecret-refreshed"


async def test_normal_rate_limit_maps_stable_code() -> None:
    http = FakeHttpClient([{"status": 429, "error": "rate limited UID=secret"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RATE_LIMITED"
    assert "secret" not in result.error_message


async def test_normal_strategy_treats_string_status_2_as_success() -> None:
    http = FakeHttpClient([{"status": "2", "file_id": "target-fid"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert result.target_file_id == "target-fid"
    assert result.status_code == 2


async def test_normal_strategy_rejects_rapid_success_without_file_id() -> None:
    http = FakeHttpClient([{"status": "2"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"
    assert result.status_code == 2


async def test_normal_strategy_maps_nonnumeric_status_to_stable_miss() -> None:
    http = FakeHttpClient([{"status": "ok", "error": "unexpected"}])
    strategy = Pan115NormalRapidStrategy(cookie="UID=secret", http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISS"
    assert result.status_code == 0


async def test_open_rate_limit_with_method_only_provider_redacts_access_token() -> None:
    http = FakeHttpClient([{"status": 429, "message": "rate limit plainsecret"}])
    strategy = Pan115OpenRapidStrategy(token_provider=MethodOnlyTokenProvider(), http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RATE_LIMITED"
    assert "plainsecret" not in result.error_message


async def test_open_strategy_treats_string_status_2_as_success() -> None:
    http = FakeHttpClient([{"status": "2", "file_id": "target-fid"}])
    strategy = Pan115OpenRapidStrategy(token_provider=MethodOnlyTokenProvider(), http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is True
    assert result.target_file_id == "target-fid"
    assert result.status_code == 2


async def test_open_strategy_rejects_rapid_success_without_file_id() -> None:
    http = FakeHttpClient([{"status": "2"}])
    strategy = Pan115OpenRapidStrategy(token_provider=MethodOnlyTokenProvider(), http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"
    assert result.status_code == 2


async def test_open_strategy_maps_nonnumeric_status_to_stable_miss() -> None:
    http = FakeHttpClient([{"status": "ok", "message": "unexpected"}])
    strategy = Pan115OpenRapidStrategy(token_provider=MethodOnlyTokenProvider(), http_client=http, proof_builder=proof_builder())

    result = await strategy.rapid_upload(request(), FakeReader())

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISS"
    assert result.status_code == 0
