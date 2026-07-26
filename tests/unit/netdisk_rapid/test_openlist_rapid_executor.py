from __future__ import annotations

from dataclasses import replace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    HashBundle,
    RapidUploadResult,
    SourceDisposition,
    SourceObject,
    TransferMode,
)
from services.netdisk_rapid.openlist_rapid_executor import OpenListRapidExecutor
from services.netdisk_rapid.openlist_source_resolver import ResolvedOpenListSource

pytestmark = pytest.mark.asyncio


class RecordingReader:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return b"a" * length


class RecordingTarget:
    def __init__(self, result: RapidUploadResult, *, sign_check: tuple[int, int] | None = None) -> None:
        self.result = result
        self.sign_check = sign_check
        self.calls = []

    async def rapid_upload(self, request, range_reader):
        self.calls.append((request, range_reader))
        if self.sign_check is not None:
            await range_reader.read_range(*self.sign_check)
        return self.result


def resolved_source(*, sha1: str | None, reader: RecordingReader | None, size: int = 1024 * 1024) -> ResolvedOpenListSource:
    source = SourceObject(
        provider="openlist",
        identity="openlist:/source/Movie.mkv",
        path="/source/Movie.mkv",
        name="Movie.mkv",
        size=size,
        is_dir=False,
        hashes=HashBundle(sha1=sha1, provenance="openlist"),
    )
    return ResolvedOpenListSource(source, reader, SourceDisposition.PERSISTENT_PATH)


async def test_missing_openlist_sha1_fails_without_reading_source_or_calling_target() -> None:
    reader = RecordingReader()
    target = RecordingTarget(RapidUploadResult(True, "file-1", 2, True))
    executor = OpenListRapidExecutor(targets={"115_normal": target})

    result = await executor.attempt(
        resolved_source(sha1=None, reader=reader),
        target_cid="0",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.success is False
    assert result.error_code == "SOURCE_HASH_UNAVAILABLE"
    assert result.transfer_mode is TransferMode.REJECT
    assert reader.calls == []
    assert target.calls == []


async def test_invalid_openlist_sha1_fails_without_reading_source() -> None:
    reader = RecordingReader()
    target = RecordingTarget(RapidUploadResult(True, "file-1", 2, True))
    executor = OpenListRapidExecutor(targets={"115_normal": target})

    result = await executor.attempt(
        resolved_source(sha1="not-a-sha1", reader=reader),
        target_cid="0",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.error_code == "SOURCE_HASH_UNAVAILABLE"
    assert reader.calls == []
    assert target.calls == []


async def test_valid_openlist_sha1_reads_only_preid_and_target_sign_check_ranges() -> None:
    reader = RecordingReader()
    target = RecordingTarget(
        RapidUploadResult(True, "file-1", 2, True),
        sign_check=(900_000, 4),
    )
    executor = OpenListRapidExecutor(targets={"115_normal": target})

    result = await executor.attempt(
        resolved_source(sha1="A" * 40, reader=reader),
        target_cid="123",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.success is True
    assert result.transfer_mode is TransferMode.TARGET_HASH_RAPID
    assert reader.calls == [(0, 128 * 1024), (900_000, 4)]
    request = target.calls[0][0]
    assert request.full_sha1 == "A" * 40
    assert request.target_cid == "123"
    assert request.preid
    assert {attempt.phase for attempt in result.attempts} == {
        "source_metadata_bridge",
        "target_rapid_init",
        "target_sign_check",
    }


async def test_target_failure_is_returned_for_openlist_transfer_fallback() -> None:
    reader = RecordingReader()
    target = RecordingTarget(RapidUploadResult(False, None, 429, False, "TARGET_RATE_LIMITED", "rate limited"))
    executor = OpenListRapidExecutor(targets={"115_normal": target})

    result = await executor.attempt(
        resolved_source(sha1="B" * 40, reader=reader),
        target_cid="0",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.success is False
    assert result.error_code == "TARGET_RATE_LIMITED"
    assert result.error_message == "rate limited"
    assert result.attempts[-1].phase == "target_rapid_init"


async def test_unconfigured_target_returns_failure_instead_of_raising() -> None:
    reader = RecordingReader()
    executor = OpenListRapidExecutor(targets={})

    result = await executor.attempt(
        resolved_source(sha1="C" * 40, reader=reader),
        target_cid="0",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.success is False
    assert result.error_code == "TARGET_TRANSPORT_NOT_CONFIGURED"
    assert reader.calls == []


async def test_target_domain_error_is_returned_for_transfer_fallback() -> None:
    class RaisingTarget:
        async def rapid_upload(self, request, range_reader):
            raise NetdiskRapidError("TARGET_AUTH_FAILED", "auth failed")

    reader = RecordingReader()
    executor = OpenListRapidExecutor(targets={"115_normal": RaisingTarget()})

    result = await executor.attempt(
        replace(resolved_source(sha1="D" * 40, reader=reader)),
        target_cid="0",
        target_type="115_normal",
        progress_sink=None,
    )

    assert result.success is False
    assert result.error_code == "TARGET_AUTH_FAILED"
    assert result.error_message == "auth failed"
