from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import (
    MaterialMode,
    RapidUploadRequest,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
)
from services.netdisk_rapid.sanitization import redact_sensitive_text

_MAX_PREID_BYTES = 128 * 1024


class OpenListRapidExecutor:
    """Attempt 115 hash rapid upload using metadata already exposed by OpenList."""

    def __init__(
        self,
        *,
        targets: dict[str, Any],
        material_resolver: RapidMaterialResolver | None = None,
    ) -> None:
        self._targets = dict(targets)
        self._material_resolver = material_resolver or RapidMaterialResolver(preid_size=_MAX_PREID_BYTES)

    async def attempt(
        self,
        resolved: Any,
        *,
        target_cid: str,
        target_type: str,
        progress_sink: StageProgressSink | None,
    ) -> TransferUsecaseResult:
        source = resolved.source
        sha1 = self._normalize_sha1(getattr(source.hashes, "sha1", None))
        if sha1 is None:
            return self._source_failure("SOURCE_HASH_UNAVAILABLE", "OpenList source has no usable SHA1")

        target = self._targets.get(target_type)
        if target is None:
            return self._source_failure(
                "TARGET_TRANSPORT_NOT_CONFIGURED",
                f"target transport is not configured: {target_type}",
            )

        await self._emit(progress_sink, TaskStatus.PREFLIGHTING, 0, source.size)
        try:
            material = await self._material_resolver.resolve_from_source(
                source,
                resolved.range_reader,
                SourceStage.OPENLIST,
            )
        except NetdiskRapidError as exc:
            return self._source_failure(exc.code, exc.message)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return self._source_failure("SOURCE_RANGE_UNAVAILABLE", exc)

        source_attempt = TransferAttemptRecord(
            TransferMode.METADATA_BRIDGE,
            error_code=None if material.mode is not MaterialMode.REJECT else material.reason,
            error_message=None if material.mode is not MaterialMode.REJECT else f"source rejected: {material.reason}",
            material_mode=material.mode,
            source_stage=SourceStage.OPENLIST,
            reason="openlist_sha1",
            phase="source_metadata_bridge",
        )
        if material.mode is MaterialMode.REJECT or material.full_sha1 is None or material.preid is None:
            return TransferUsecaseResult(
                False,
                TransferMode.REJECT,
                (source_attempt,),
                material.reason,
                f"source rejected: {material.reason}",
            )

        await self._emit(progress_sink, TaskStatus.RAPIDING, 0, material.size)
        request = RapidUploadRequest(
            material.name,
            material.size,
            material.full_sha1,
            material.preid,
            target_cid,
            source.identity,
        )
        try:
            upload_result = await maybe_await(target.rapid_upload(request, resolved.range_reader))
        except NetdiskRapidError as exc:
            return self._target_failure(source_attempt, material, exc.code, exc.message)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return self._target_failure(
                source_attempt,
                material,
                "TARGET_RAPID_ATTEMPT_FAILED",
                exc,
            )

        target_attempt = TransferAttemptRecord(
            TransferMode.TARGET_HASH_RAPID,
            upload_result.error_code,
            redact_sensitive_text(upload_result.error_message) if upload_result.error_message else None,
            material.mode,
            material.source_stage,
            material.reason,
            phase="target_rapid_init",
        )
        attempts = [source_attempt, target_attempt]
        if upload_result.success:
            attempts.append(
                TransferAttemptRecord(
                    TransferMode.TARGET_HASH_RAPID,
                    material_mode=material.mode,
                    source_stage=material.source_stage,
                    reason="target_sign_check",
                    phase="target_sign_check",
                )
            )
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID, tuple(attempts))
        return TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            tuple(attempts),
            upload_result.error_code,
            redact_sensitive_text(upload_result.error_message) if upload_result.error_message else None,
        )

    @staticmethod
    def _normalize_sha1(value: object) -> str | None:
        normalized = str(value or "").strip().upper()
        if len(normalized) != 40 or any(character not in "0123456789ABCDEF" for character in normalized):
            return None
        return normalized

    @staticmethod
    async def _emit(
        progress_sink: StageProgressSink | None,
        status: TaskStatus,
        done: int,
        total: int,
    ) -> None:
        if progress_sink is not None:
            await maybe_await(progress_sink(status, max(0, done), max(0, total)))

    @staticmethod
    def _source_failure(code: str, message: object) -> TransferUsecaseResult:
        sanitized = redact_sensitive_text(message)
        return TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            (
                TransferAttemptRecord(
                    TransferMode.REJECT,
                    code,
                    sanitized,
                    MaterialMode.REJECT,
                    SourceStage.OPENLIST,
                    "openlist_sha1",
                    phase="source_metadata_bridge",
                ),
            ),
            code,
            sanitized,
        )

    @staticmethod
    def _target_failure(source_attempt, material, code: str, message: object) -> TransferUsecaseResult:
        sanitized = redact_sensitive_text(message)
        target_attempt = TransferAttemptRecord(
            TransferMode.TARGET_HASH_RAPID,
            code,
            sanitized,
            material.mode,
            material.source_stage,
            material.reason,
            phase="target_rapid_init",
        )
        return TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            (source_attempt, target_attempt),
            code,
            sanitized,
        )
