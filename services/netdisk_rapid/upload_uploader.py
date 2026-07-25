from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader, RapidUploadResult
from services.netdisk_rapid.sanitization import redact_sensitive_text


@dataclass(frozen=True)
class UploadFallbackRequest:
    source_identity: str
    file_name: str
    file_size: int
    target_cid: str
    file_sha1: str | None = None


@dataclass(frozen=True)
class UploadChunk:
    offset: int
    data: bytes


@dataclass(frozen=True)
class UploadSession:
    upload_id: str
    target_file_id: str | None = None


@dataclass(frozen=True)
class _ChunkOutcome:
    """单个分片的处理结果：advanced=推进字节数；terminal 非 None 时须立即终止上传。"""

    advanced: int = 0
    terminal: RapidUploadResult | None = None


class UploadProgressSink(Protocol):
    def __call__(self, done: int, total: int) -> Awaitable[None] | None: ...


class CancelToken(Protocol):
    def cancel_requested(self) -> bool: ...


class UploadTargetStrategy(Protocol):
    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession: ...

    async def upload_chunk(self, session: UploadSession, chunk: UploadChunk) -> None: ...

    async def complete_upload(self, session: UploadSession) -> RapidUploadResult: ...

    async def abort_upload(self, session: UploadSession) -> None: ...


class DirectUploadTargetStrategy(Protocol):
    async def upload_file(
        self,
        request: UploadFallbackRequest,
        reader: RangeReader,
        *,
        progress_sink: UploadProgressSink | Callable[[int, int], Awaitable[None] | None] | None = None,
    ) -> RapidUploadResult: ...


class UploadFallbackUploader:
    def __init__(self, *, chunk_size: int = 4 * 1024 * 1024, max_retries: int = 2) -> None:
        self.chunk_size = _safe_int(chunk_size, default=4 * 1024 * 1024, minimum=1)
        self.max_retries = _safe_int(max_retries, default=2, minimum=0)

    async def upload(
        self,
        request: UploadFallbackRequest,
        reader: RangeReader | None,
        target_strategy: UploadTargetStrategy | DirectUploadTargetStrategy,
        *,
        progress_sink: UploadProgressSink | Callable[[int, int], Awaitable[None] | None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> RapidUploadResult:
        if not isinstance(request.file_size, int) or isinstance(request.file_size, bool) or request.file_size < 0:
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_FAILED", "file_size must be non-negative")
        if reader is None:
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_SOURCE_UNAVAILABLE", "source reader is unavailable")
        # 两条互斥路径：策略暴露 upload_file 时走一次性直传，否则走分片续传。
        direct_upload = getattr(target_strategy, "upload_file", None)
        if callable(direct_upload):
            return await self._upload_direct(direct_upload, request, reader, progress_sink=progress_sink, cancel_token=cancel_token)
        return await self._upload_chunked(target_strategy, request, reader, progress_sink=progress_sink, cancel_token=cancel_token)

    async def _upload_direct(
        self,
        direct_upload: Callable[..., object],
        request: UploadFallbackRequest,
        reader: RangeReader,
        *,
        progress_sink: UploadProgressSink | Callable[[int, int], Awaitable[None] | None] | None,
        cancel_token: CancelToken | None,
    ) -> RapidUploadResult:
        if _cancel_requested(cancel_token):
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_CANCELLED", "upload fallback cancelled")
        direct_progress = progress_sink
        if progress_sink is not None:

            async def _direct_progress(done: int, total: int) -> None:
                await maybe_await(progress_sink(done, total))

            direct_progress = _direct_progress
        try:
            return await maybe_await(direct_upload(request, reader, progress_sink=direct_progress))
        except NetdiskRapidError as exc:
            return RapidUploadResult(False, None, None, False, exc.code, redact_sensitive_text(exc.message))
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_FAILED", redact_sensitive_text(exc))

    async def _upload_chunked(
        self,
        target_strategy: UploadTargetStrategy,
        request: UploadFallbackRequest,
        reader: RangeReader,
        *,
        progress_sink: UploadProgressSink | Callable[[int, int], Awaitable[None] | None] | None,
        cancel_token: CancelToken | None,
    ) -> RapidUploadResult:
        session: UploadSession | None = None
        try:
            session = await maybe_await(target_strategy.begin_upload(request))
            offset = 0
            while offset < request.file_size:
                chunk_result = await self._transfer_chunk(target_strategy, session, request, reader, offset, cancel_token=cancel_token)
                if chunk_result.terminal is not None:
                    return chunk_result.terminal
                offset += chunk_result.advanced
                if progress_sink is not None:
                    await maybe_await(progress_sink(offset, request.file_size))
            if _cancel_requested(cancel_token):
                await self._abort(target_strategy, session)
                return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_CANCELLED", "upload fallback cancelled")
            return await maybe_await(target_strategy.complete_upload(session))
        except NetdiskRapidError as exc:
            if session is not None:
                await self._abort(target_strategy, session)
            return RapidUploadResult(False, None, None, False, exc.code, redact_sensitive_text(exc.message))
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if session is not None:
                await self._abort(target_strategy, session)
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_FAILED", redact_sensitive_text(exc))

    async def _transfer_chunk(
        self,
        target_strategy: UploadTargetStrategy,
        session: UploadSession,
        request: UploadFallbackRequest,
        reader: RangeReader,
        offset: int,
        *,
        cancel_token: CancelToken | None,
    ) -> _ChunkOutcome:
        """读并上传单个分片。返回推进字节数，或需终止上传的结果（已在内部 abort）。"""

        async def _fail(code: str, message: str) -> _ChunkOutcome:
            await self._abort(target_strategy, session)
            return _ChunkOutcome(terminal=RapidUploadResult(False, None, None, False, code, message))

        if _cancel_requested(cancel_token):
            return await _fail("UPLOAD_FALLBACK_CANCELLED", "upload fallback cancelled")
        length = min(self.chunk_size, request.file_size - offset)
        data = await maybe_await(reader.read_range(offset, length))
        if not data:
            return await _fail("UPLOAD_FALLBACK_FAILED", f"empty source chunk at offset {offset}")
        if len(data) != length:
            return await _fail("UPLOAD_FALLBACK_FAILED", f"source chunk length mismatch at offset {offset}")
        uploaded = await self._upload_chunk_with_retries(target_strategy, session, UploadChunk(offset=offset, data=data))
        if uploaded is not None:
            await self._abort(target_strategy, session)
            return _ChunkOutcome(terminal=uploaded)
        return _ChunkOutcome(advanced=len(data))

    async def _upload_chunk_with_retries(
        self,
        target_strategy: UploadTargetStrategy,
        session: UploadSession,
        chunk: UploadChunk,
    ) -> RapidUploadResult | None:
        attempts = 0
        while True:
            try:
                await maybe_await(target_strategy.upload_chunk(session, chunk))
                return None
            except TimeoutError as exc:
                attempts += 1
                if attempts > self.max_retries:
                    return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_TIMEOUT", redact_sensitive_text(exc))
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_FAILED", redact_sensitive_text(exc))

    async def _abort(self, target_strategy: UploadTargetStrategy, session: UploadSession) -> None:
        try:
            await maybe_await(target_strategy.abort_upload(session))
        except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError):
            return


def _cancel_requested(cancel_token: CancelToken | None) -> bool:
    if cancel_token is None:
        return False
    checker = getattr(cancel_token, "cancel_requested", None)
    if callable(checker):
        value = checker()
        if inspect.isawaitable(value):
            raise RuntimeError("async cancel token is not supported in sync check")
        return value is True
    return False


def _safe_int(value: object, *, default: int, minimum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, parsed)
