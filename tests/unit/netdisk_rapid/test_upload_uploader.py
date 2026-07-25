from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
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


class ShortReader:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        if offset == 0:
            return b"ab"
        return b"c"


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


class DomainErrorTargetStrategy(FakeTargetStrategy):
    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        raise NetdiskRapidError("UPLOAD_FALLBACK_FAILED", "target upload response was not valid JSON")


class DirectUploadTargetStrategy:
    def __init__(self) -> None:
        self.requests: list[UploadFallbackRequest] = []
        self.payloads: list[bytes] = []

    async def upload_file(self, request, reader, *, progress_sink=None):
        self.requests.append(request)
        self.payloads.append(await reader.read_range(0, request.file_size))
        if progress_sink is not None:
            await progress_sink(request.file_size, request.file_size)
        return RapidUploadResult(True, "target-file", 1, False)

    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        raise AssertionError("direct upload target must not use placeholder begin/chunk/complete endpoints")


class CancelToken:
    def __init__(self, cancel_after_calls: int | None = None) -> None:
        self.cancel_after_calls = cancel_after_calls
        self.calls = 0

    def cancel_requested(self) -> bool:
        self.calls += 1
        return self.cancel_after_calls is not None and self.calls > self.cancel_after_calls


class StringFalseCancelToken:
    def cancel_requested(self) -> str:
        return "false"


async def test_uploader_treats_nonnumeric_constructor_options_as_defaults() -> None:
    uploader = UploadFallbackUploader(chunk_size="bad", max_retries="bad")

    assert uploader.chunk_size == 4 * 1024 * 1024
    assert uploader.max_retries == 2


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


async def test_uploader_does_not_cancel_for_string_false_cancel_token() -> None:
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(
        UploadFallbackRequest("source-1", "a.mkv", 3, "0"),
        FakeReader(b"abc"),
        target,
        cancel_token=StringFalseCancelToken(),
    )

    assert result.success is True
    assert target.chunks == [b"abc"]
    assert target.completed
    assert target.aborted == []


async def test_uploader_rejects_negative_file_size_before_starting_target_upload() -> None:
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", -1, "0"), FakeReader(b"abc"), target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []
    assert target.aborted == []


async def test_uploader_rejects_boolean_file_size_before_starting_target_upload() -> None:
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", False, "0"), FakeReader(b"abc"), target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []
    assert target.aborted == []


async def test_uploader_rejects_noninteger_file_size_before_starting_target_upload() -> None:
    target = FakeTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", "6", "0"), FakeReader(b"abc"), target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []
    assert target.aborted == []


async def test_uploader_aborts_when_source_reader_returns_short_chunk() -> None:
    target = FakeTargetStrategy()
    reader = ShortReader()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", 3, "0"), reader, target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "chunk length" in (result.error_message or "")
    assert reader.calls == [(0, 3)]
    assert target.chunks == []
    assert target.completed == []
    assert target.aborted


async def test_uploader_converts_target_domain_error_to_failure_result() -> None:
    target = DomainErrorTargetStrategy()
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(UploadFallbackRequest("source-1", "a.mkv", 3, "0"), FakeReader(b"abc"), target)

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert result.error_message == "target upload response was not valid JSON"


async def test_uploader_prefers_direct_target_upload_without_chunk_session_protocol() -> None:
    target = DirectUploadTargetStrategy()
    progress: list[tuple[int, int]] = []
    uploader = UploadFallbackUploader(chunk_size=3, max_retries=1)

    result = await uploader.upload(
        UploadFallbackRequest("source-1", "a.mkv", 6, "0", file_sha1="A" * 40),
        FakeReader(b"abcdef"),
        target,
        progress_sink=lambda done, total: progress.append((done, total)),
    )

    assert result.success is True
    assert target.requests[0].file_sha1 == "A" * 40
    assert target.payloads == [b"abcdef"]
    assert progress == [(6, 6)]
