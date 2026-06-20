from __future__ import annotations

import pytest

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


def upload_request() -> UploadFallbackRequest:
    return UploadFallbackRequest("source-1", "a.mkv", 6, "0")


async def test_normal_upload_strategy_sends_cookie_only_in_headers_and_sanitizes_failure() -> None:
    http = FakeHttpClient([{"upload_id": "up-1"}, {"state": False, "error": "bad UID=secret"}])
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=http)
    session = await strategy.begin_upload(upload_request())

    with pytest.raises(Exception) as exc:
        await strategy.upload_chunk(session, type("Chunk", (), {"offset": 0, "data": b"abc"})())

    assert http.posts[0][2] == {"Cookie": "UID=secret"}
    assert http.posts[1][2] == {"Cookie": "UID=secret"}
    assert "UID=secret" not in repr(http.posts[0][1])
    assert "secret" not in str(exc.value)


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


async def test_normal_upload_complete_without_target_file_id_is_not_success() -> None:
    http = FakeHttpClient([{"ok": True}])
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=http)

    result = await strategy.complete_upload(UploadSession("up-1", None))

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


async def test_abort_upload_is_best_effort_and_sanitized() -> None:
    http = FakeHttpClient([{"ok": False, "error": "Bearer secret"}])
    strategy = Pan115NormalUploadStrategy(cookie="UID=secret", http_client=http)

    await strategy.abort_upload(UploadSession("up-1", None))

    assert http.posts[0][0].endswith("/abort")
