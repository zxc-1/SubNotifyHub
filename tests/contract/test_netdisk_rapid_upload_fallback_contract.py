from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidUploadResult
from services.netdisk_rapid.targets.pan115 import Pan115NormalUploadStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenUploadStrategy
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadSession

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

    def post(self, url, data=None, json=None, headers=None, content=None):
        self.posts.append((url, data if data is not None else json, headers or {}, content))
        payload = self.responses.pop(0)
        if isinstance(payload, tuple):
            body, status_code = payload
            return FakeResponse(body, status_code)
        return FakeResponse(payload)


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


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


class FakeSdkUploadClient:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response or {"state": True, "file_id": "fid"}
        self.error = error
        self.calls: list[dict[str, object]] = []

    async def upload_file(self, file, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        await file.seek(0)
        assert await file.read(6) == b"abcdef"
        await kwargs["reporthook"](6)
        return self.response


def upload_request() -> UploadFallbackRequest:
    return UploadFallbackRequest("source-1", "a.mkv", 6, "0", file_sha1="A" * 40)


async def test_normal_upload_strategy_uses_sdk_oss_contract_without_placeholder_http_endpoints() -> None:
    sdk = FakeSdkUploadClient()
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", sdk_client=sdk)
    progress: list[tuple[int, int]] = []

    result = await strategy.upload_file(
        upload_request(),
        FakeReader(),
        progress_sink=lambda done, total: progress.append((done, total)),
    )

    assert result == RapidUploadResult(True, "fid", 1, False)
    assert sdk.calls[0]["filesha1"] == "A" * 40
    assert sdk.calls[0]["partsize"] == -1
    assert sdk.calls[0]["async_"] is True
    assert "UID=secret" not in repr(sdk.calls[0])
    assert progress == [(6, 6)]


async def test_open_upload_strategy_refreshes_once_on_401_and_never_puts_token_in_payload() -> None:
    http = FakeHttpClient([({"code": 401, "message": "expired access-1"}, 401), {"upload_id": "up-1"}, {"file_id": "fid"}])
    provider = FakeTokenProvider()
    strategy = Pan115OpenUploadStrategy(token_provider=provider, http_client=http)

    session = await strategy.begin_upload(upload_request())
    result = await strategy.complete_upload(session)

    assert result == RapidUploadResult(True, "fid", 1, False)
    assert provider.refresh_count == 1
    assert http.posts[0][2] == {"Authorization": "Bearer access-1"}
    assert http.posts[1][2] == {"Authorization": "Bearer access-2"}
    assert "access-1" not in repr(http.posts[0][1])


async def test_normal_sdk_upload_without_target_file_id_is_not_success() -> None:
    sdk = FakeSdkUploadClient(response={"state": True})
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", sdk_client=sdk)

    result = await strategy.upload_file(upload_request(), FakeReader())

    assert result.success is False
    assert result.target_file_id is None
    assert result.error_code == "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID"


async def test_open_upload_complete_without_target_file_id_is_not_success() -> None:
    http = FakeHttpClient([{"ok": True}])
    provider = FakeTokenProvider()
    strategy = Pan115OpenUploadStrategy(token_provider=provider, http_client=http)

    result = await strategy.complete_upload(UploadSession("up-1", None))

    assert result.success is False
    assert result.target_file_id is None
    assert result.error_code == "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID"


async def test_normal_sdk_upload_failure_is_sanitized() -> None:
    sdk = FakeSdkUploadClient(error=OSError("UID=secret https://oss.example.test/object"))
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", sdk_client=sdk)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await strategy.upload_file(upload_request(), FakeReader())

    assert exc_info.value.code == "UPLOAD_FALLBACK_FAILED"
    assert "UID=secret" not in exc_info.value.message
    assert "oss.example.test" not in exc_info.value.message
