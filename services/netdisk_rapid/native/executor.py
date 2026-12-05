from __future__ import annotations

import asyncio
import hashlib
import inspect
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from threading import Lock
from typing import Any, Callable

from httpx import HTTPError

from core.metrics import metrics
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.provider_registry import connection_provider_id
from services.netdisk_rapid.sanitization import redact_sensitive_text

from .content import ResolvedNativeSource, TargetWriteResult, UploadCheckpoint

_SPOOL_BYTES_LOCK = Lock()
_SPOOL_BYTES_BY_TASK: dict[str, int] = {}


@dataclass(frozen=True, slots=True)
class TargetCredentialContext:
    """Non-secret ownership metadata for a target credential lease."""

    account_id: str | None
    credential_revision: int | None


def _target_cookie_fingerprint(credential) -> str:
    cookie = getattr(credential, "values", {}).get("cookie")
    if not isinstance(cookie, str) or not cookie.strip():
        raise NetdiskRapidError("TARGET_AUTH_MISSING", "115 target credential identity cannot be verified")
    return hashlib.sha256(cookie.strip().encode()).hexdigest()


class _CancellableContent:
    def __init__(self, content, cancel_requested):
        self.content = content
        self.cancel_requested = cancel_requested

    def __getattr__(self, name):
        return getattr(self.content, name)

    def check(self):
        NativeRapidExecutor._raise_if_cancelled(self.cancel_requested)

    async def read_range(self, offset, length):
        self.check()
        value = await self.content.read_range(offset, length)
        self.check()
        return value

    async def iter_bytes(self, offset=0):
        self.check()
        async for chunk in self.content.iter_bytes(offset):
            self.check()
            yield chunk
            self.check()


def _record_spool_task_bytes(task_id: str, size: int) -> None:
    with _SPOOL_BYTES_LOCK:
        _SPOOL_BYTES_BY_TASK[str(task_id)] = max(0, int(size))
        total = sum(_SPOOL_BYTES_BY_TASK.values())
    metrics.set_gauge("netdisk_spool_bytes", total)


def _clear_spool_task_bytes(task_id: str) -> None:
    with _SPOOL_BYTES_LOCK:
        _SPOOL_BYTES_BY_TASK.pop(str(task_id), None)
        total = sum(_SPOOL_BYTES_BY_TASK.values())
    metrics.set_gauge("netdisk_spool_bytes", total)


def _invoke_target_writer_factory(
    factory: Callable[..., Any],
    target_type: str,
    credential: Any | None,
    context: TargetCredentialContext,
) -> Any:
    """Pass ownership metadata only to factories that opt into it."""

    try:
        parameters = inspect.signature(factory).parameters.values()
    except (TypeError, ValueError):
        parameters = ()
    accepts_context = any(parameter.name == "target_context" for parameter in parameters) or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
    )
    if accepts_context:
        return factory(target_type, credential, target_context=context)
    return factory(target_type, credential)


def _metric_provider(value: object) -> str:
    try:
        return connection_provider_id(str(value or ""))
    except NetdiskRapidError:
        return "unknown"


def _metric_target(value: object) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized in {"115_normal", "115_open"} else "other"


def _metric_phase(result: TransferUsecaseResult | None = None, code: str | None = None) -> str:
    if code == "NATIVE_TRANSFER_CANCELLED":
        return "cancel"
    if result is not None:
        mode = result.transfer_mode.value
        if mode in {TransferMode.TARGET_HASH_RAPID.value, TransferMode.TARGET_NATIVE_UPLOAD.value}:
            return mode
    return "execute"


def _record_native_result(
    provider_id: str,
    task: TransferTaskRecord,
    result: TransferUsecaseResult,
    *,
    source_size: int | None = None,
) -> None:
    outcome = "success" if result.success else ("cancelled" if result.error_code == "NATIVE_TRANSFER_CANCELLED" else "failed")
    metrics.inc(
        "netdisk_native_tasks_total",
        labels={"provider": provider_id, "outcome": outcome, "phase": _metric_phase(result)},
    )
    if result.success and result.transfer_mode is TransferMode.TARGET_NATIVE_UPLOAD:
        metrics.inc(
            "netdisk_upload_bytes_total",
            max(0, int(source_size if source_size is not None else getattr(task, "total_bytes", 0) or 0)),
            labels={"target": _metric_target(task.target_type)},
        )


def _record_native_exception(provider_id: str, exc: BaseException) -> None:
    code = getattr(exc, "code", None)
    metrics.inc(
        "netdisk_native_tasks_total",
        labels={
            "provider": provider_id,
            "outcome": "cancelled" if code == "NATIVE_TRANSFER_CANCELLED" else "failed",
            "phase": _metric_phase(code=code),
        },
    )


def _record_cleanup_pending(provider_id: str, cleanup_type: str) -> None:
    metrics.inc(
        "netdisk_cleanup_pending_total",
        labels={"provider": provider_id, "type": cleanup_type if cleanup_type in {"spool", "source"} else "other"},
    )


class NativeRapidExecutor:
    def __init__(
        self,
        *,
        store: Any,
        source_registry: Any,
        credential_resolver: Any,
        task_secret_service: Any,
        target_writer_factory: Callable[..., Any],
        spool_store: Any,
        ordinary_upload_enabled: bool,
        secret_lease_ttl: timedelta = timedelta(minutes=30),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.source_registry = source_registry
        self.credential_resolver = credential_resolver
        self.task_secret_service = task_secret_service
        self.target_writer_factory = target_writer_factory
        self.spool_store = spool_store
        self.ordinary_upload_enabled = bool(ordinary_upload_enabled)
        self.secret_lease_ttl = secret_lease_ttl
        self._clock = clock or (lambda: datetime.now(UTC))

    async def release_task(self, task: TransferTaskRecord) -> None:
        latest = await self.store.get_task(task.task_id)
        if latest is None or latest.status not in {TaskStatus.CANCELLED, TaskStatus.CANCEL_REQUESTED}:
            return
        checkpoint = UploadCheckpoint.from_json(latest.upload_checkpoint_json)
        if checkpoint is not None and (checkpoint.upload_id or checkpoint.completion_requested) and not checkpoint.target_file_id:
            async with self._target_writer(latest) as writer:
                await maybe_await(writer.cancel(checkpoint))
        await self.spool_store.cleanup(task.task_id)
        await self._clear_spool_state(task.task_id)
        if checkpoint is not None and not checkpoint.target_file_id:
            await self._clear_upload_checkpoint(task.task_id)
        if latest.source_temp_resource_id:
            resource = await self.store.get_temp_resource(latest.source_temp_resource_id)
            if resource is not None and resource.cleanup_status != "done":
                await self.store.release_temp_resource_owner(resource.resource_id, task.task_id, resource.lifecycle_version)

    async def discard_task(self, task: TransferTaskRecord) -> None:
        checkpoint = UploadCheckpoint.from_json(task.upload_checkpoint_json)
        if checkpoint is not None and (checkpoint.upload_id or checkpoint.completion_requested) and not checkpoint.target_file_id:
            async with self._target_writer(task) as writer:
                await maybe_await(writer.cancel(checkpoint))
            await self._clear_upload_checkpoint(task.task_id)
        await self.spool_store.cleanup(task.task_id)
        await self._clear_spool_state(task.task_id)
        _clear_spool_task_bytes(task.task_id)
        if task.source_temp_resource_id:
            resource = await self.store.get_temp_resource(task.source_temp_resource_id)
            if resource is not None and resource.cleanup_status != "done":
                await self.store.release_temp_resource_owner(resource.resource_id, task.task_id, resource.lifecycle_version)

    async def execute(
        self,
        task: TransferTaskRecord,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        try:
            if cancel_requested():
                result = self._failure("NATIVE_TRANSFER_CANCELLED", "native transfer was cancelled")
                _record_native_result(_metric_provider(task.provider), task, result)
                return result
            provider_id = self._validate_task(task)
            provider = self.source_registry.require(provider_id)
            completed = UploadCheckpoint.from_json(task.upload_checkpoint_json)
            if completed is not None and not self._allows_upload(task) and not (completed.target_file_id and completed.receipt_reused):
                result = self._failure("RAPID_UPLOAD_POLICY_CONFLICT", "ordinary upload checkpoint conflicts with the task upload policy")
                _record_native_result(provider_id, task, result)
                return result
            if completed is not None and completed.target_file_id:
                result = await self._resume_delivered(task, completed, provider, provider_id, progress_sink)
                _record_native_result(provider_id, task, result, source_size=completed.receipt_size)
                return result
            if task.spool_path is not None and task.spool_sha1 is not None:
                source = await self._resume_spooled(task, provider, provider_id)
            else:
                source = await self._resolve_source(task, provider, provider_id)
            if source.content is not None:
                source = replace(source, content=_CancellableContent(source.content, cancel_requested))
            try:
                result = await self._execute_resolved_source(
                    task,
                    source,
                    provider,
                    provider_id,
                    progress_sink=progress_sink,
                    cancel_requested=cancel_requested,
                )
            except BaseException as exc:
                await self._cleanup_source_after_exception(task, provider, provider_id, source, exc)
                raise
            _record_native_result(provider_id, task, result, source_size=source.size)
            return result
        except BaseException as exc:
            if isinstance(exc, NetdiskRapidError) and exc.code == "NATIVE_TRANSFER_CANCELLED":
                await self.spool_store.cleanup(task.task_id)
                await self._clear_spool_state(task.task_id)
                result = self._failure(exc.code, exc.message)
                _record_native_result(_metric_provider(task.provider), task, result)
                return result
            _record_native_exception(_metric_provider(locals().get("provider_id", task.provider)), exc)
            raise

    async def _resume_delivered(self, task, checkpoint, provider, provider_id, progress_sink):
        if checkpoint.receipt_name is None or checkpoint.receipt_size is None or checkpoint.receipt_sha1 is None or checkpoint.target_cid != task.target_cid:
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "completed target receipt is incomplete")
        from services.netdisk_rapid.models import HashBundle

        from .content import NativeTempResource

        temporary = None
        if task.source_temp_resource_id:
            record = await self.store.get_temp_resource(task.source_temp_resource_id)
            if record is not None and record.cleanup_status != "done":
                if record.lifecycle_version != task.source_temp_resource_version:
                    raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "source cleanup checkpoint changed")
                kind = getattr(provider, "_resource_kind", f"{provider_id}_saved_folder")
                temporary = NativeTempResource(record.resource_id, kind, record.lifecycle_version, task.task_id)
        source = ResolvedNativeSource(
            provider_id,
            task.source_identity,
            checkpoint.receipt_name,
            checkpoint.receipt_size,
            HashBundle(sha1=checkpoint.receipt_sha1),
            content=None,
            temp_resource=temporary,
        )
        result = TargetWriteResult(
            True,
            checkpoint.target_file_id,
            source.name,
            source.size,
            source.hashes.sha1,
            reused=checkpoint.receipt_reused,
            checkpoint=checkpoint,
            target_cid=task.target_cid,
        )
        await self._emit(progress_sink, TaskStatus.PREFLIGHTING, source.size, source.size)
        async with self._target_writer(task) as writer:
            mode = TransferMode.TARGET_HASH_RAPID if checkpoint.receipt_reused else TransferMode.TARGET_NATIVE_UPLOAD
            return await self._verified_result(writer, result, source, task, mode, provider, provider_id)

    async def _resume_spooled(self, task, provider, provider_id):
        from services.netdisk_rapid.models import HashBundle

        from .content import NativeTempResource

        ready = await self.spool_store.load_ready(task.task_id)
        if str(ready.path) != task.spool_path or ready.sha1 != _normalize_sha1(task.spool_sha1):
            raise NetdiskRapidError("SPOOL_READY_INVALID", "persisted spool checkpoint does not match ready content")
        temporary = None
        if task.source_temp_resource_id:
            resource = await self.store.get_temp_resource(task.source_temp_resource_id)
            if resource is not None and resource.cleanup_status != "done":
                if resource.lifecycle_version != task.source_temp_resource_version:
                    raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "source cleanup checkpoint changed")
                temporary = NativeTempResource(
                    resource.resource_id, getattr(provider, "_resource_kind", f"{provider_id}_saved_folder"), resource.lifecycle_version, task.task_id
                )
        checkpoint = UploadCheckpoint.from_json(task.upload_checkpoint_json)
        name = checkpoint.receipt_name if checkpoint and checkpoint.receipt_name else task.source_entry_path.rsplit("/", 1)[-1]
        return ResolvedNativeSource(provider_id, task.source_identity, name, ready.size, HashBundle(sha1=ready.sha1), ready, temporary)

    async def _execute_resolved_source(
        self,
        task: TransferTaskRecord,
        source: ResolvedNativeSource,
        provider: Any,
        provider_id: str,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        await self._emit(progress_sink, TaskStatus.PREFLIGHTING, 0, source.size)
        if cancel_requested():
            return await self._finish_failed_source(
                self._failure("NATIVE_TRANSFER_CANCELLED", "native transfer was cancelled"),
                task,
                provider,
                provider_id,
                source,
            )

        async with self._target_writer(task) as writer:
            checkpoint = UploadCheckpoint.from_json(task.upload_checkpoint_json)
            if checkpoint is None:
                source = await self._ensure_rapid_material(task, source, progress_sink)
                self._raise_if_cancelled(cancel_requested)
                source, rapid_result = await self._attempt_rapid(task, source, writer, progress_sink, cancel_requested)
                if rapid_result.success and rapid_result.reused:
                    return await self._verified_result(writer, rapid_result, source, task, TransferMode.TARGET_HASH_RAPID, provider, provider_id)
                if rapid_result.success:
                    return await self._finish_failed_source(
                        self._failure("TARGET_RAPID_RECEIPT_INVALID", "target rapid receipt does not prove hash reuse"), task, provider, provider_id, source
                    )
                if rapid_result.error_code != "TARGET_RAPID_MISS":
                    return await self._finish_failed_source(
                        self._failure(
                            rapid_result.error_code or "TARGET_RAPID_ATTEMPT_FAILED",
                            rapid_result.error_message or "target rapid attempt failed",
                            mode=TransferMode.TARGET_HASH_RAPID,
                        ),
                        task,
                        provider,
                        provider_id,
                        source,
                    )
                if not self._allows_upload(task):
                    code = "RAPID_MISS" if task.allow_ordinary_upload is False else "TARGET_RAPID_MISS"
                    return await self._finish_failed_source(
                        self._failure(code, "target rapid miss and ordinary upload is disabled"),
                        task,
                        provider,
                        provider_id,
                        source,
                    )

            source = await self._ensure_upload_material(task, source, progress_sink)
            if cancel_requested():
                return await self._cancelled_result(task, writer, checkpoint, provider, provider_id, source)

            active_checkpoint = checkpoint

            async def save_checkpoint(value: UploadCheckpoint) -> None:
                nonlocal active_checkpoint
                active_checkpoint = value
                await maybe_await(self.store.update_task(task.task_id, TransferTaskPatch(upload_checkpoint_json=value.to_json())))

            async def upload_progress(status: TaskStatus, done: int, total: int) -> None:
                self._raise_if_cancelled(cancel_requested)
                await self._emit(progress_sink, status, done, total)
                self._raise_if_cancelled(cancel_requested)

            try:
                upload_result = await maybe_await(
                    writer.upload(
                        source,
                        task.target_cid,
                        checkpoint,
                        upload_progress,
                        checkpoint_sink=save_checkpoint,
                    )
                )
            except NetdiskRapidError as exc:
                if exc.code == "NATIVE_TRANSFER_CANCELLED":
                    return await self._cancelled_result(task, writer, active_checkpoint, provider, provider_id, source)
                return await self._finish_failed_source(
                    self._failure(exc.code, exc.message, mode=TransferMode.TARGET_NATIVE_UPLOAD),
                    task,
                    provider,
                    provider_id,
                    source,
                )
            mode = TransferMode.TARGET_HASH_RAPID if upload_result.reused else TransferMode.TARGET_NATIVE_UPLOAD
            return await self._verified_result(writer, upload_result, source, task, mode, provider, provider_id)

    def _allows_upload(self, task: TransferTaskRecord) -> bool:
        return self.ordinary_upload_enabled and task.allow_ordinary_upload is not False

    async def _attempt_rapid(self, task, source, writer, progress_sink, cancel_requested):
        rapid_result = await maybe_await(writer.rapid(source, task.target_cid))
        if rapid_result.error_code == "TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE" and self.ordinary_upload_enabled:
            source = await self._ensure_spooled(task, source, progress_sink)
            self._raise_if_cancelled(cancel_requested)
            rapid_result = await maybe_await(writer.rapid(source, task.target_cid))
        return source, rapid_result

    async def _resolve_source(self, task: TransferTaskRecord, provider: Any, provider_id: str) -> ResolvedNativeSource:
        async with self._credential_lease(task.source_account_id) as source_credential:
            await self._renew_secret(task, provider_id)
            async with self._secret_lease(task, provider_id) as access_secret:
                source = await maybe_await(provider.resolve(task, source_credential, access_secret))
                if not isinstance(source, ResolvedNativeSource):
                    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native provider returned an invalid source")
                if source.temp_resource is not None:
                    await maybe_await(
                        self.store.update_task(
                            task.task_id,
                            TransferTaskPatch(
                                source_temp_resource_id=source.temp_resource.resource_id,
                                source_temp_resource_version=source.temp_resource.lifecycle_version,
                            ),
                        )
                    )
                try:
                    content = await maybe_await(provider.refresh_content(source, source_credential, access_secret))
                    if content is None:
                        raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native source content is unavailable")
                except BaseException as exc:
                    if source.temp_resource is not None:
                        try:
                            await maybe_await(provider.cleanup(source.temp_resource, source_credential, access_secret))
                        except BaseException as cleanup_exc:
                            _record_cleanup_pending(provider_id, "source")
                            exc.add_note(f"native source cleanup also failed: {type(cleanup_exc).__name__}")
                    raise
                return replace(source, content=content)

    async def _ensure_rapid_material(
        self,
        task: TransferTaskRecord,
        source: ResolvedNativeSource,
        progress_sink: StageProgressSink | None,
    ) -> ResolvedNativeSource:
        sha1 = _normalize_sha1(source.hashes.sha1)
        if sha1 is not None:
            return replace(source, hashes=replace(source.hashes, sha1=sha1))
        return await self._ensure_spooled(task, source, progress_sink)

    async def _ensure_spooled(
        self,
        task: TransferTaskRecord,
        source: ResolvedNativeSource,
        progress_sink: StageProgressSink | None,
    ) -> ResolvedNativeSource:
        await self._emit(progress_sink, TaskStatus.HASHING, 0, source.size)
        if source.content is None:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native source content is unavailable")
        ready = await self.spool_store.materialize(task.task_id, source.content, expected_size=source.size)
        known_sha1 = _normalize_sha1(source.hashes.sha1)
        if known_sha1 is not None and ready.sha1 != known_sha1:
            await self.spool_store.cleanup(task.task_id)
            await self._clear_spool_state(task.task_id)
            raise NetdiskRapidError("SOURCE_HASH_MISMATCH", "downloaded content does not match the source SHA1")
        persisted_path = str(task.spool_path or "").strip() or None
        persisted_sha1 = _normalize_sha1(task.spool_sha1)
        if (persisted_path is None) != (persisted_sha1 is None) or (
            persisted_path is not None and (persisted_path != str(ready.path) or persisted_sha1 != ready.sha1)
        ):
            raise NetdiskRapidError("SPOOL_READY_INVALID", "persisted spool checkpoint does not match ready content")
        await maybe_await(
            self.store.update_task(
                task.task_id,
                TransferTaskPatch(spool_path=str(ready.path), spool_sha1=ready.sha1, total_bytes=ready.size),
            )
        )
        _record_spool_task_bytes(task.task_id, ready.size)
        await self._emit(progress_sink, TaskStatus.HASHING, ready.size, ready.size)
        return replace(source, size=ready.size, hashes=replace(source.hashes, sha1=ready.sha1), content=ready)

    async def _ensure_upload_material(
        self,
        task: TransferTaskRecord,
        source: ResolvedNativeSource,
        progress_sink: StageProgressSink | None,
    ) -> ResolvedNativeSource:
        has_persisted_spool = task.spool_path is not None or task.spool_sha1 is not None
        if not has_persisted_spool and callable(getattr(source.content, "open_file", None)):
            return source
        return await self._ensure_spooled(task, source, progress_sink)

    async def _verified_result(
        self,
        writer: Any,
        result: TargetWriteResult,
        source: ResolvedNativeSource,
        task: TransferTaskRecord,
        mode: TransferMode,
        provider: Any,
        provider_id: str,
    ) -> TransferUsecaseResult:
        if not result.success or not result.target_file_id:
            return await self._finish_failed_source(
                self._failure("TARGET_UPLOAD_VERIFY_FAILED", "target file metadata did not match native source", mode=mode),
                task,
                provider,
                provider_id,
                source,
            )
        current = await self.store.get_task(task.task_id)
        checkpoint = UploadCheckpoint.from_json(current.upload_checkpoint_json) if current is not None else None
        checkpoint = replace(
            checkpoint or UploadCheckpoint(""),
            target_file_id=result.target_file_id,
            receipt_name=source.name,
            receipt_size=source.size,
            receipt_sha1=source.hashes.sha1,
            receipt_reused=mode is TransferMode.TARGET_HASH_RAPID,
            target_cid=task.target_cid,
        )
        await self.store.update_task(task.task_id, TransferTaskPatch(upload_checkpoint_json=checkpoint.to_json()))
        if not await maybe_await(writer.verify(result, source)):
            return await self._finish_failed_source(
                self._failure("TARGET_UPLOAD_VERIFY_FAILED", "target file metadata did not match native source", mode=mode),
                task,
                provider,
                provider_id,
                source,
            )
        attempts = [
            TransferAttemptRecord(
                mode,
                material_mode=MaterialMode.STRICT_RAPID,
                source_stage=SourceStage.NATIVE,
                reason="native_sha1" if mode is TransferMode.TARGET_HASH_RAPID else "native_upload",
                phase="target_verify",
            )
        ]
        try:
            await self.spool_store.cleanup(task.task_id)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            # Keep the verified target receipt if cleanup or terminal commit is interrupted.
            _record_cleanup_pending(provider_id, "spool")
            attempts.append(
                TransferAttemptRecord(
                    mode,
                    "SPOOL_CLEANUP_PENDING",
                    "native spool cleanup remains pending",
                    MaterialMode.STRICT_RAPID,
                    SourceStage.NATIVE,
                    "spool_cleanup",
                    phase="spool_cleanup",
                )
            )
        else:
            await self._clear_spool_state(task.task_id)
            _clear_spool_task_bytes(task.task_id)
        if source.temp_resource is not None:
            try:
                await self._cleanup_source(task, provider, provider_id, source)
            except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
                _record_cleanup_pending(provider_id, "source")
                attempts.append(
                    TransferAttemptRecord(
                        mode,
                        "NATIVE_SOURCE_CLEANUP_PENDING",
                        "native source cleanup remains pending",
                        MaterialMode.STRICT_RAPID,
                        SourceStage.NATIVE,
                        "native_cleanup",
                        phase="source_cleanup",
                    )
                )
        return TransferUsecaseResult(
            True,
            mode,
            tuple(attempts),
        )

    async def _cancelled_result(
        self,
        task: TransferTaskRecord,
        writer: Any,
        checkpoint: UploadCheckpoint | None,
        provider: Any,
        provider_id: str,
        source: ResolvedNativeSource,
    ) -> TransferUsecaseResult:
        result = self._failure("NATIVE_TRANSFER_CANCELLED", "native transfer was cancelled", mode=TransferMode.TARGET_NATIVE_UPLOAD)
        attempts = list(result.attempts)
        cancel_pending = False
        if checkpoint is not None:
            try:
                await maybe_await(writer.cancel(checkpoint))
            except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                cancel_pending = True
                code = exc.code if isinstance(exc, NetdiskRapidError) else "TARGET_UPLOAD_CANCEL_FAILED"
                attempts.append(
                    TransferAttemptRecord(
                        TransferMode.TARGET_NATIVE_UPLOAD,
                        code,
                        "native upload cancel remains pending",
                        MaterialMode.REJECT,
                        SourceStage.NATIVE,
                        "upload_cancel",
                        phase="upload_cancel",
                    )
                )
        try:
            await self.spool_store.cleanup(task.task_id)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            _record_cleanup_pending(provider_id, "spool")
            attempts.append(
                TransferAttemptRecord(
                    TransferMode.TARGET_NATIVE_UPLOAD,
                    "SPOOL_CLEANUP_PENDING",
                    "native spool cleanup remains pending",
                    MaterialMode.REJECT,
                    SourceStage.NATIVE,
                    "spool_cleanup",
                    phase="spool_cleanup",
                )
            )
        else:
            if cancel_pending:
                await self._clear_spool_state(task.task_id)
            else:
                await self._clear_runtime_state(task.task_id)
                _clear_spool_task_bytes(task.task_id)
        return await self._finish_failed_source(
            replace(result, attempts=tuple(attempts)),
            task,
            provider,
            provider_id,
            source,
        )

    async def _finish_failed_source(
        self,
        result: TransferUsecaseResult,
        task: TransferTaskRecord,
        provider: Any,
        provider_id: str,
        source: ResolvedNativeSource,
    ) -> TransferUsecaseResult:
        if source.temp_resource is None:
            return result
        try:
            await self._cleanup_source(task, provider, provider_id, source)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            _record_cleanup_pending(provider_id, "source")
            attempt = TransferAttemptRecord(
                result.transfer_mode,
                "NATIVE_SOURCE_CLEANUP_PENDING",
                "native source cleanup remains pending",
                MaterialMode.REJECT,
                SourceStage.NATIVE,
                "native_cleanup",
                phase="source_cleanup",
            )
            return replace(result, attempts=(*result.attempts, attempt))
        return result

    async def _cleanup_source_after_exception(
        self,
        task: TransferTaskRecord,
        provider: Any,
        provider_id: str,
        source: ResolvedNativeSource,
        original_error: BaseException,
    ) -> None:
        if isinstance(original_error, asyncio.CancelledError):
            # Worker shutdown interrupts execution without cancelling the persisted task.
            # Keep its saved copy and owner so startup can resume that same resource.
            return
        if source.temp_resource is None:
            return
        try:
            await self._cleanup_source(task, provider, provider_id, source)
        except BaseException as cleanup_exc:
            _record_cleanup_pending(provider_id, "source")
            original_error.add_note(f"native source cleanup also failed: {type(cleanup_exc).__name__}")

    async def _cleanup_source(self, task: TransferTaskRecord, provider: Any, provider_id: str, source: ResolvedNativeSource) -> None:
        async with self._credential_lease(task.source_account_id, refresh_allowed=False, cleanup_only=True) as source_credential:
            await maybe_await(provider.cleanup(source.temp_resource, source_credential, None))

    async def _clear_runtime_state(self, task_id: str) -> None:
        await maybe_await(
            self.store.update_task(
                task_id,
                TransferTaskPatch(upload_checkpoint_json=None, spool_path=None, spool_sha1=None),
            )
        )

    async def _clear_upload_checkpoint(self, task_id: str) -> None:
        await maybe_await(self.store.update_task(task_id, TransferTaskPatch(upload_checkpoint_json=None)))

    async def _clear_spool_state(self, task_id: str) -> None:
        await maybe_await(self.store.update_task(task_id, TransferTaskPatch(spool_path=None, spool_sha1=None)))

    async def _renew_secret(self, task: TransferTaskRecord, provider_id: str) -> None:
        if task.source_secret_ref is None:
            return
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        await self.task_secret_service.renew(
            secret_ref=task.source_secret_ref,
            owner_type="task",
            owner_id=task.task_id,
            provider_id=provider_id,
            expires_at=now.astimezone(UTC) + self.secret_lease_ttl,
        )

    @asynccontextmanager
    async def _credential_lease(self, account_id: str | None, *, refresh_allowed=None, cleanup_only=False, expected_revision=None):
        if account_id is None:
            yield None
            return
        if self.credential_resolver is None:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native credential resolver is unavailable")
        from services.netdisk_connections.native_refresh import native_credential_scope, native_refresh_store

        store = native_refresh_store(self.credential_resolver)
        if store is not None:
            if refresh_allowed is None:
                account = await maybe_await(store.get_account(account_id))
                refresh_allowed = account is not None and account.provider_id in {"aliyun", "pikpak", "thunder"}
            async with native_credential_scope(
                self.credential_resolver,
                account_id,
                refresh_allowed=refresh_allowed,
                cleanup_only=cleanup_only,
                expected_revision=expected_revision,
            ) as scope:
                yield scope.credential
            return
        lease = self.credential_resolver.lease(account_id)
        if hasattr(lease, "__await__"):
            lease = await lease
        try:
            async with lease as credential:
                yield credential
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            if getattr(exc, "code", None) == "CREDENTIAL_REVISION_CONFLICT":
                raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "account credential refresh is in progress or requires recovery") from None
            raise

    async def target_credential_fingerprint(self, account_id: str) -> str:
        async with self._credential_lease(account_id, refresh_allowed=False) as credential:
            return _target_cookie_fingerprint(credential)

    @asynccontextmanager
    async def _target_writer(self, task: TransferTaskRecord):
        # Capture before reading credentials so concurrent reauthorization causes
        # a CAS conflict instead of pairing old tokens with a newer revision.
        context = TargetCredentialContext(
            account_id=task.target_account_id,
            credential_revision=await self._target_credential_revision(task.target_account_id),
        )
        async with self._credential_lease(
            task.target_account_id,
            refresh_allowed=task.target_type == "115_open",
            expected_revision=context.credential_revision,
        ) as target_credential:
            if task.target_credential_fingerprint is not None and not compare_digest(
                task.target_credential_fingerprint, _target_cookie_fingerprint(target_credential)
            ):
                raise NetdiskRapidError("ACCOUNT_IDENTITY_CHANGED", "Rapid target credentials changed after verification")
            writer = await maybe_await(_invoke_target_writer_factory(self.target_writer_factory, task.target_type, target_credential, context))
            try:
                yield writer
            finally:
                closer = getattr(writer, "close", None) or getattr(writer, "aclose", None)
                if callable(closer):
                    await maybe_await(closer())

    async def _target_credential_revision(self, account_id: str | None) -> int | None:
        if not account_id or self.credential_resolver is None:
            return None
        getter = getattr(self.credential_resolver, "get_account", None)
        if not callable(getter):
            store = getattr(self.credential_resolver, "store", None)
            getter = getattr(store, "get_account", None)
        if not callable(getter):
            return None
        try:
            account = await maybe_await(getter(account_id))
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
            return None
        revision = getattr(account, "credential_revision", None)
        if isinstance(revision, int) and not isinstance(revision, bool) and revision > 0:
            return revision
        return None

    @asynccontextmanager
    async def _secret_lease(self, task: TransferTaskRecord, provider_id: str):
        if task.source_secret_ref is None:
            yield None
            return
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        async with self.task_secret_service.lease(
            secret_ref=task.source_secret_ref,
            owner_type="task",
            owner_id=task.task_id,
            provider_id=provider_id,
        ) as secret:
            yield secret

    @staticmethod
    async def _emit(progress_sink: StageProgressSink | None, status: TaskStatus, done: int, total: int) -> None:
        if progress_sink is not None:
            await maybe_await(progress_sink(status, max(0, done), max(0, total)))

    @staticmethod
    def _raise_if_cancelled(cancel_requested: Callable[[], bool]) -> None:
        if cancel_requested():
            raise NetdiskRapidError("NATIVE_TRANSFER_CANCELLED", "native transfer was cancelled")

    @staticmethod
    def _validate_task(task: TransferTaskRecord) -> str:
        if task.source_type != "provider_share_entry" or not task.source_share_id or not task.source_entry_ref or not task.source_entry_path:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native task locator is incomplete")
        return connection_provider_id(task.provider)

    @staticmethod
    def _failure(code: str, message: object, *, mode: TransferMode = TransferMode.REJECT) -> TransferUsecaseResult:
        sanitized = redact_sensitive_text(message)
        return TransferUsecaseResult(
            False,
            mode,
            (
                TransferAttemptRecord(
                    mode,
                    code,
                    sanitized,
                    MaterialMode.REJECT,
                    SourceStage.NATIVE,
                    "native_execution",
                    phase="native_execution",
                ),
            ),
            code,
            sanitized,
        )


def _normalize_sha1(value: object) -> str | None:
    normalized = str(value or "").strip().upper()
    if len(normalized) != 40 or any(character not in "0123456789ABCDEF" for character in normalized):
        return None
    return normalized


__all__ = ["NativeRapidExecutor"]
