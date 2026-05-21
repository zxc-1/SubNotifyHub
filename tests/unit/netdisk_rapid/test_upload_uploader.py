from __future__ import annotations

import pytest

from services.netdisk_rapid.models import RapidUploadResult
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadFallbackUploader, UploadSession

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.calls: list[tuple[int, int]] = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return self.data[offset : offset + length]


class FakeTargetStrategy:
    def __init__(self) -> None:
        self.started = []
        self.chunks: list[bytes] = []
        self.completed: list[UploadSession] = []
        self.aborted: list[UploadSession] = []
        self.failures_before_success = 0

    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        self.started.append(request)
        return UploadSession(upload_id="upload-1", target_file_id=None)

    async def upload_chunk(self, session: UploadSession, chunk) -> None:
        if self.failures_before_success > 0:
            self.failures_before_success -= 1
            raise TimeoutError("chunk timeout")
        self.chunks.append(chunk.data)

    async def complete_upload(self, session: UploadSession) -> RapidUploadResult:
        self.completed.append(session)
        return RapidUploadResult(True, "target-file", 1, False)

    async def abort_upload(self, session: UploadSession) -> None:
        self.aborted.append(session)


class CancelToken:
    def __init__(self, cancel_after_calls: int | None = None) -> None:
        self.cancel_after_calls = cancel_after_calls
        self.calls = 0

    def cancel_requested(self) -> bool:
        self.calls += 1
        return self.cancel_after_calls is not None and self.calls > self.cancel_after_calls


async def test_uploader_reads_chunks_updates_progress_and_completes() -> None:
    progress: list[tuple[int, int]] = []
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(
        UploadFallbackRequest("source-1", "a.mkv", 6, "0"),
        FakeReader(b"abcdef"),
        target,
        progress_sink=lambda done, total: progress.append((done, total)),
        cancel_token=CancelToken(),
    )

    assert result.success is True
    assert target.chunks == [b"abc", b"def"]
    assert progress == [(3, 6), (6, 6)]
    assert target.completed
    assert target.aborted == []


async def test_uploader_retries_chunk_timeout_then_succeeds() -> None:
    target = FakeTargetStrategy()
    target.failures_before_success = 1
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=2)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", 3, "0"), FakeReader(b"abc"), target)

    assert result.success is True
    assert target.chunks == [b"abc"]
    assert target.aborted == []


async def test_uploader_aborts_after_retry_exhaustion() -> None:
    target = FakeTargetStrategy()
    target.failures_before_success = 99
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", 3, "0"), FakeReader(b"abc"), target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_TIMEOUT"
    assert target.aborted


async def test_uploader_cancel_aborts_and_returns_cancelled() -> None:
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(
        UploadFallbackRequest("source-1", "a.mkv", 6, "0"),
        FakeReader(b"abcdef"),
        target,
        cancel_token=CancelToken(cancel_after_calls=1),
    )

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_CANCELLED"
    assert target.aborted
