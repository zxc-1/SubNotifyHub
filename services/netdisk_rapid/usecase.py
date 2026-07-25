from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from inspect import Parameter, signature
from itertools import count
from typing import Awaitable, Callable, Literal

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.fallback_planner import FallbackPlanner
from services.netdisk_rapid.models import (
    MaterialMode,
    OpenListInput,
    RangeReader,
    RapidMaterial,
    RapidUploadRequest,
    RapidUploadResult,
    SameProviderReceiveCandidate,
    ShareInput,
    SourceObject,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.options import EffectiveRapidOptions
from services.netdisk_rapid.range_reader import PreflightDownload
from services.netdisk_rapid.targets.base import RapidTargetStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_fallback import DisabledUploadFallback, UploadFallbackPolicy

TargetType = Literal["115_normal", "115_open"]
SourceType = Literal["share_url", "openlist_path", "openlist_share", "dynamic_share"]
StageProgressSink = Callable[[TaskStatus, int, int], Awaitable[None] | None]
ByteProgressSink = Callable[[int, int], Awaitable[None] | None]


@dataclass(frozen=True)
class TransferUsecaseResult:
    success: bool
    transfer_mode: TransferMode
    attempts: tuple[TransferAttemptRecord, ...] = field(default_factory=tuple)
    error_code: str | None = None
    error_message: str | None = None
    # 待确认闸门第三态：非空表示任务需暂停等 TG 确认（既不成功也不失败）。
    # pending_reason ∈ {"oversize"(确认点A), "upload_fallback"(确认点B)}；pending_name/pending_size 供 TG 渲染。
    pending_reason: str | None = None
    pending_name: str | None = None
    pending_size: int = 0

    @property
    def pending_confirmation(self) -> bool:
        return self.pending_reason is not None


@dataclass(frozen=True)
class _PreflightFailure:
    source: SourceObject | None
    error_code: str
    error_message: str


def _upload_accepts_metadata(upload) -> bool:
    try:
        params = signature(upload).parameters.values()
    except (TypeError, ValueError):
        return True
    for param in params:
        if param.kind is Parameter.VAR_KEYWORD:
            return True
        if param.kind in {Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD} and param.name in {
            "file_name",
            "file_size",
            "file_sha1",
            "target_type",
        }:
            return True
    return False


def _callable_accepts_keyword(callable_obj, name: str) -> bool:
    try:
        params = signature(callable_obj).parameters.values()
    except (TypeError, ValueError):
        return True
    return any(
        param.kind is Parameter.VAR_KEYWORD or (param.kind in {Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD} and param.name == name)
        for param in params
    )


async def _emit_progress(
    progress_sink: StageProgressSink | None,
    status: TaskStatus,
    done: int,
    total: int,
) -> None:
    if progress_sink is not None:
        await maybe_await(progress_sink(status, done, total))


def _byte_progress_sink(
    progress_sink: StageProgressSink | None,
    status: TaskStatus,
) -> ByteProgressSink | None:
    if progress_sink is None:
        return None

    async def _report(done: int, total: int) -> None:
        await _emit_progress(progress_sink, status, done, total)

    return _report


class NetdiskRapidUsecase:
    _task_seq = count(1)

    def __init__(
        self,
        detector,
        native_registry,
        same_provider_receiver,
        openlist_fallback,
        openlist_adapter,
        material_resolver,
        targets: dict[TargetType, RapidTargetStrategy],
        *,
        store: InMemoryNetdiskRapidStore | None = None,
        preflight: PreflightDownload | None = None,
        uploader=None,
        upload_policy: UploadFallbackPolicy | None = None,
    ) -> None:
        self.detector = detector
        self.native_registry = native_registry
        self.same_provider_receiver = same_provider_receiver
        self.openlist_fallback = openlist_fallback
        self.openlist_adapter = openlist_adapter
        self.material_resolver = material_resolver
        self.targets = targets
        self.store = store or InMemoryNetdiskRapidStore()
        self.preflight = preflight or PreflightDownload()
        self.uploader = uploader or DisabledUploadFallback()
        self.upload_policy = upload_policy or UploadFallbackPolicy(enabled=False, max_bytes=0)
        self.fallback_planner = FallbackPlanner()

    async def transfer_share(
        self,
        share: ShareInput,
        *,
        target_cid: str,
        target_type: TargetType,
        options: EffectiveRapidOptions | None = None,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult:
        attempts: list[TransferAttemptRecord] = []
        detected = await maybe_await(self.detector.detect(share))
        await _emit_progress(progress_sink, TaskStatus.PROBING_NATIVE, 0, 0)
        native_result = await maybe_await(self.native_registry.probe(detected))
        if native_result.error_code is not None:
            self.store.save_probe_failure(detected.provider, detected.share_id, native_result.error_code)
            attempts.append(
                TransferAttemptRecord(
                    TransferMode.REJECT,
                    native_result.error_code,
                    native_result.error_message,
                    MaterialMode.REJECT,
                    SourceStage.NATIVE,
                    "native_probe",
                    phase="native_probe",
                )
            )
        if target_type == "115_normal" and native_result.receive_candidate is not None:
            await _emit_progress(progress_sink, TaskStatus.RECEIVING, 0, native_result.receive_candidate.size)
            receive_result = await maybe_await(self.same_provider_receiver.receive(native_result.receive_candidate, target_cid=target_cid))
            receive_identity = self._receive_identity(
                detected.provider,
                detected.share_id,
                native_result.receive_candidate.file_id,
                native_result.receive_candidate.size,
            )
            if receive_result.success:
                self._save_task_record(
                    source_type="share_url",
                    provider=detected.provider,
                    source_identity=receive_identity,
                    source_path=native_result.receive_candidate.file_id,
                    target_cid=target_cid,
                    target_type=target_type,
                    transfer_mode=TransferMode.SAME_PROVIDER_RECEIVE,
                    material_mode=MaterialMode.REJECT,
                    source_stage=SourceStage.NATIVE,
                    status=TaskStatus.SUCCESS,
                )
                return TransferUsecaseResult(True, TransferMode.SAME_PROVIDER_RECEIVE, tuple(attempts))
            self._save_task_record(
                source_type="share_url",
                provider=detected.provider,
                source_identity=receive_identity,
                source_path=native_result.receive_candidate.file_id,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=TransferMode.SAME_PROVIDER_RECEIVE,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.NATIVE,
                status=TaskStatus.FAILED,
                error_code=receive_result.error_code,
                error_message=receive_result.error_message,
            )
            attempts.append(
                TransferAttemptRecord(
                    TransferMode.SAME_PROVIDER_RECEIVE,
                    receive_result.error_code,
                    receive_result.error_message,
                    MaterialMode.REJECT,
                    SourceStage.NATIVE,
                    "same_provider_receive",
                    phase="same_provider_receive",
                )
            )
        if native_result.has_strict_material:
            identity = self._native_source_identity(detected.provider, detected.share_id, native_result.source_object, native_result.material)
            await _emit_progress(
                progress_sink,
                TaskStatus.PREFLIGHTING,
                0,
                int(getattr(native_result.material, "size", 0) or 0),
            )
            reader, preflight_failure = await self._preflight_native_reader(native_result.source_object, native_result.range_reader)
            if reader is None:
                error_code = preflight_failure.error_code if preflight_failure is not None else "SOURCE_RANGE_UNAVAILABLE"
                error_message = preflight_failure.error_message if preflight_failure is not None else "native source range unavailable"
                self._save_task_record(
                    source_type="share_url",
                    provider=detected.provider,
                    source_identity=identity,
                    source_path=detected.share_id,
                    target_cid=target_cid,
                    target_type=target_type,
                    transfer_mode=TransferMode.REJECT,
                    material_mode=MaterialMode.REJECT,
                    source_stage=SourceStage.NATIVE,
                    status=TaskStatus.FAILED,
                    error_code=error_code,
                    error_message=error_message,
                )
                return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), error_code, error_message)
            if native_result.source_object is not None and native_result.material is not None:
                self._save_material_if_ready(native_result.source_object, native_result.material)
            return await self._rapid(
                native_result.material,
                reader,
                target_cid,
                target_type,
                identity,
                attempts,
                source_type="share_url",
                provider=detected.provider,
                source_path=detected.share_id,
                options=options,
                source=native_result.source_object,
                progress_sink=progress_sink,
            )
        try:
            fallback = await maybe_await(self.openlist_fallback.resolve_dynamic_share(detected))
        except NetdiskRapidError as exc:
            attempts.append(
                TransferAttemptRecord(
                    TransferMode.REJECT,
                    exc.code,
                    str(exc),
                    MaterialMode.REJECT,
                    SourceStage.NONE,
                    "dynamic_openlist_fallback",
                )
            )
            self._save_task_record(
                source_type="share_url",
                provider=detected.provider,
                source_identity=f"share:{detected.provider}:{detected.share_id}",
                source_path=detected.share_id,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=TransferMode.REJECT,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.NONE,
                status=TaskStatus.FAILED,
                error_code=exc.code,
                error_message=str(exc),
            )
            return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), exc.code, str(exc))
        release = getattr(fallback, "release", None)
        try:
            return await self._from_source(
                fallback.source,
                fallback.range_reader,
                target_cid,
                target_type,
                attempts,
                source_type="dynamic_share",
                options=options,
                progress_sink=progress_sink,
            )
        finally:
            if release is not None:
                await maybe_await(release())

    async def transfer_openlist(
        self,
        source_input: OpenListInput,
        *,
        target_cid: str,
        target_type: TargetType,
        options: EffectiveRapidOptions | None = None,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult:
        source = await maybe_await(self.openlist_adapter.object_for_input(source_input))
        fallback = await maybe_await(self.openlist_fallback.resolve_source(source))
        source_type: SourceType = "openlist_share" if source_input.kind == "share" else "openlist_path"
        return await self._from_source(
            fallback.source,
            fallback.range_reader,
            target_cid,
            target_type,
            [],
            source_type=source_type,
            options=options,
            progress_sink=progress_sink,
        )

    async def _from_source(
        self,
        source: SourceObject,
        reader: RangeReader | None,
        target_cid: str,
        target_type: TargetType,
        attempts: list[TransferAttemptRecord],
        *,
        source_type: SourceType,
        options: EffectiveRapidOptions | None = None,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult:
        if source.is_dir:
            material = await self._resolve_material(
                source,
                None,
                SourceStage.OPENLIST,
                options,
                target_type=target_type,
                progress_sink=progress_sink,
            )
            self._save_task_for_source(source, target_cid, target_type, material, TransferMode.REJECT, TaskStatus.FAILED, source_type)
            return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), material.reason, f"source rejected: {material.reason}")
        attempts.append(
            TransferAttemptRecord(
                TransferMode.METADATA_BRIDGE,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.OPENLIST,
                reason="source_metadata_bridge",
                phase="source_metadata_bridge",
            )
        )
        await _emit_progress(progress_sink, TaskStatus.PREFLIGHTING, 0, source.size)
        source, reader, preflight_failure = await self._preflight_reader(source, reader)
        attempts.append(
            TransferAttemptRecord(
                TransferMode.METADATA_BRIDGE,
                error_code=None if reader is not None else (preflight_failure.error_code if preflight_failure is not None else "SOURCE_RANGE_UNAVAILABLE"),
                error_message=None
                if reader is not None
                else (preflight_failure.error_message if preflight_failure is not None else "source range unavailable"),
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.OPENLIST,
                reason="preflight_range",
                phase="preflight_range",
            )
        )
        if reader is None:
            error_code = preflight_failure.error_code if preflight_failure is not None else "SOURCE_RANGE_UNAVAILABLE"
            error_message = preflight_failure.error_message if preflight_failure is not None else "source range unavailable"
            self._save_task_record(
                source_type=source_type,
                provider=source.provider,
                source_identity=source.identity,
                source_path=source.path,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=TransferMode.REJECT,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.OPENLIST,
                status=TaskStatus.FAILED,
                error_code=error_code,
                error_message=error_message,
            )
            return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), error_code, error_message)
        await _emit_progress(progress_sink, TaskStatus.HASHING, 0, source.size)
        material = await self._resolve_material(
            source,
            reader,
            SourceStage.OPENLIST,
            options,
            target_type=target_type,
            progress_sink=progress_sink,
        )
        self._save_material_if_ready(source, material)
        if material.mode is MaterialMode.REJECT:
            recovered = await self._reject_then_upload_fallback(
                source=source,
                reader=reader,
                target_cid=target_cid,
                target_type=target_type,
                source_identity=source.identity,
                source_path=source.path,
                provider=source.provider,
                material=material,
                attempts=attempts,
                source_type=source_type,
                options=options,
                progress_sink=progress_sink,
            )
            if recovered is not None:
                return recovered
            self._save_task_for_source(source, target_cid, target_type, material, TransferMode.REJECT, TaskStatus.FAILED, source_type)
            attempts.append(TransferAttemptRecord(TransferMode.REJECT, material.reason, None, material.mode, material.source_stage, material.reason))
            return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), material.reason, f"source rejected: {material.reason}")
        return await self._rapid(
            material,
            reader,
            target_cid,
            target_type,
            source.identity,
            attempts,
            source_type=source_type,
            provider=source.provider,
            source_path=source.path,
            options=options,
            source=source,
            progress_sink=progress_sink,
        )

    def _single_confirm_gate(
        self,
        material: RapidMaterial,
        options: EffectiveRapidOptions | None,
        attempts: list[TransferAttemptRecord],
    ) -> TransferUsecaseResult | None:
        """确认点 A：单文件超软阈值时暂停等待 TG 确认，不 reject、不继续。

        阈值=0 或未配置 → 关闭（直传）。已确认恢复（skip_confirm_gate）→ 放行。
        返回非 None 表示暂停（task_runner 据此置 AWAITING_CONFIRMATION）。
        """
        if options is None:
            return None
        limit = int(getattr(options, "single_confirm_max_bytes", 0) or 0)
        if limit <= 0 or bool(getattr(options, "skip_confirm_gate", False)):
            return None
        if type(material.size) is not int or material.size <= limit:
            return None
        attempts.append(
            TransferAttemptRecord(
                TransferMode.REJECT,
                material_mode=material.mode,
                source_stage=material.source_stage,
                reason="await_confirmation.oversize",
                phase="await_confirmation",
            )
        )
        return TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            tuple(attempts),
            pending_reason="oversize",
            pending_name=material.name,
            pending_size=int(material.size),
        )

    def _upload_fallback_confirm_gate(
        self,
        material: RapidMaterial,
        options: EffectiveRapidOptions | None,
        attempts: list[TransferAttemptRecord],
    ) -> TransferUsecaseResult | None:
        """确认点 B：秒传不了、需真实上传（耗流量）前暂停等待 TG 确认。

        仅当 upload_fallback_confirm 开启且尚未确认（upload_fallback_confirmed=False）才拦。
        关闭时沿用现状静默放行。返回非 None 表示暂停。
        """
        if options is None:
            return None
        if not bool(getattr(options, "upload_fallback_confirm", False)):
            return None
        if bool(getattr(options, "upload_fallback_confirmed", False)):
            return None
        attempts.append(
            TransferAttemptRecord(
                TransferMode.REJECT,
                material_mode=material.mode,
                source_stage=material.source_stage,
                reason="await_confirmation.upload_fallback",
                phase="await_confirmation",
            )
        )
        return TransferUsecaseResult(
            False,
            TransferMode.REJECT,
            tuple(attempts),
            pending_reason="upload_fallback",
            pending_name=material.name,
            pending_size=int(material.size) if type(material.size) is int else 0,
        )

    # material 阶段就注定秒传做不到（缺可用哈希 / 超混合哈希上限），能补救的唯一路径是真实上传兜底。
    _RAPID_IMPOSSIBLE_REASONS = frozenset({"SOURCE_HYBRID_SIZE_LIMIT", "SOURCE_HASH_UNAVAILABLE", "SOURCE_HASH_UNUSABLE_FOR_TARGET"})

    async def _reject_then_upload_fallback(
        self,
        *,
        source: SourceObject,
        reader: RangeReader | None,
        target_cid: str,
        target_type: TargetType,
        source_identity: str,
        source_path: str,
        provider: str,
        material: RapidMaterial,
        attempts: list[TransferAttemptRecord],
        source_type: SourceType,
        options: EffectiveRapidOptions | None,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult | None:
        """material 阶段因『秒传物理上做不到』被拒时，尝试改走真实上传兜底（可能先弹确认点 B）。

        仅对 _RAPID_IMPOSSIBLE_REASONS 生效；且需上传兜底可用（开关开、未超上传上限、有 reader）。
        返回 None 表示不接管（调用方按原逻辑判 FAILED）；非 None 表示已挂起（确认点 B）或已完成上传。
        """
        if material.reason not in self._RAPID_IMPOSSIBLE_REASONS:
            return None
        if reader is None:
            return None
        if not self._can_upload_fallback(material.size, options):
            return None
        gate_b = self._upload_fallback_confirm_gate(material, options, attempts)
        if gate_b is not None:
            return gate_b
        await _emit_progress(progress_sink, TaskStatus.UPLOADING, 0, material.size)
        fallback_result = await self._upload_fallback(
            source_identity,
            reader,
            target_cid,
            file_name=material.name,
            file_size=material.size,
            file_sha1=material.full_sha1,
            target_type=target_type,
            progress_sink=_byte_progress_sink(progress_sink, TaskStatus.UPLOADING),
        )
        attempts.append(
            TransferAttemptRecord(
                TransferMode.RAPID_THEN_UPLOAD,
                fallback_result.error_code,
                fallback_result.error_message,
                material.mode,
                material.source_stage,
                "upload_fallback_after_reject",
                phase="upload_fallback",
            )
        )
        if fallback_result.success:
            self._save_task_record(
                source_type=source_type,
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=TransferMode.RAPID_THEN_UPLOAD,
                material_mode=material.mode,
                source_stage=material.source_stage,
                status=TaskStatus.SUCCESS,
            )
            return TransferUsecaseResult(True, TransferMode.RAPID_THEN_UPLOAD, tuple(attempts))
        self._save_task_record(
            source_type=source_type,
            provider=provider,
            source_identity=source_identity,
            source_path=source_path,
            target_cid=target_cid,
            target_type=target_type,
            transfer_mode=TransferMode.REJECT,
            material_mode=material.mode,
            source_stage=material.source_stage,
            status=TaskStatus.FAILED,
            error_code=fallback_result.error_code,
            error_message=fallback_result.error_message,
        )
        return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), fallback_result.error_code, fallback_result.error_message)

    async def _rapid(
        self,
        material: RapidMaterial | None,
        reader: RangeReader | None,
        target_cid: str,
        target_type: TargetType,
        source_identity: str,
        attempts: list[TransferAttemptRecord],
        *,
        source_type: SourceType,
        provider: str,
        source_path: str,
        options: EffectiveRapidOptions | None = None,
        source: SourceObject | None = None,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult:
        if material is None or material.full_sha1 is None or material.preid is None:
            self._save_task_record(
                source_type=source_type,
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=TransferMode.REJECT,
                material_mode=MaterialMode.REJECT,
                source_stage=SourceStage.NONE,
                status=TaskStatus.FAILED,
                error_code="SOURCE_HASH_UNAVAILABLE",
                error_message="material is incomplete",
            )
            return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), "SOURCE_HASH_UNAVAILABLE", "material is incomplete")
        gate = self._single_confirm_gate(material, options, attempts)
        if gate is not None:
            return gate
        await _emit_progress(progress_sink, TaskStatus.RAPIDING, 0, material.size)
        request = RapidUploadRequest(material.name, material.size, material.full_sha1, material.preid, target_cid, source_identity)
        upload_result = await maybe_await(self.targets[target_type].rapid_upload(request, reader))
        attempts.append(
            TransferAttemptRecord(
                TransferMode.TARGET_HASH_RAPID,
                upload_result.error_code,
                upload_result.error_message,
                material.mode,
                material.source_stage,
                material.reason,
                phase="target_rapid_init",
            )
        )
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
        if upload_result.success:
            mode = TransferMode.HYBRID_HASH_THEN_RAPID if material.mode is MaterialMode.HYBRID_HASH_THEN_RAPID else TransferMode.TARGET_HASH_RAPID
            self._save_task_record(
                source_type=source_type,
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                target_cid=target_cid,
                target_type=target_type,
                transfer_mode=mode,
                material_mode=material.mode,
                source_stage=material.source_stage,
                status=TaskStatus.SUCCESS,
            )
            return TransferUsecaseResult(True, mode, tuple(attempts))
        if source is not None:
            fallback_result = await self._run_rapid_fallbacks(
                source=source,
                reader=reader,
                target_cid=target_cid,
                target_type=target_type,
                source_identity=source_identity,
                material=material,
                attempts=attempts,
                source_type=source_type,
                provider=provider,
                source_path=source_path,
                options=options,
                rapid_result=upload_result,
                progress_sink=progress_sink,
            )
            if fallback_result is not None:
                return fallback_result
        self._save_task_record(
            source_type=source_type,
            provider=provider,
            source_identity=source_identity,
            source_path=source_path,
            target_cid=target_cid,
            target_type=target_type,
            transfer_mode=TransferMode.REJECT,
            material_mode=material.mode,
            source_stage=material.source_stage,
            status=TaskStatus.FAILED,
            error_code=upload_result.error_code,
            error_message=upload_result.error_message,
        )
        return TransferUsecaseResult(False, TransferMode.REJECT, tuple(attempts), upload_result.error_code, upload_result.error_message)

    async def _run_rapid_fallbacks(
        self,
        *,
        source: SourceObject,
        reader: RangeReader | None,
        target_cid: str,
        target_type: TargetType,
        source_identity: str,
        material: RapidMaterial,
        attempts: list[TransferAttemptRecord],
        source_type: SourceType,
        provider: str,
        source_path: str,
        options: EffectiveRapidOptions | None,
        rapid_result: RapidUploadResult,
        progress_sink: StageProgressSink | None = None,
    ) -> TransferUsecaseResult | None:
        plan = self.fallback_planner.plan(
            source=source,
            target_type=target_type,
            rapid_result=rapid_result,
            allow_upload_fallback=self._can_upload_fallback(material.size, options),
        )
        for action in plan:
            if action.name == "same_provider_receive":
                candidate = self._same_provider_candidate_from_source(source)
                if candidate is None:
                    continue
                await _emit_progress(progress_sink, TaskStatus.RECEIVING, 0, candidate.size)
                receive_result = await maybe_await(self.same_provider_receiver.receive(candidate, target_cid=target_cid))
                attempts.append(
                    TransferAttemptRecord(
                        TransferMode.SAME_PROVIDER_RECEIVE,
                        receive_result.error_code,
                        receive_result.error_message,
                        material.mode,
                        material.source_stage,
                        "same_provider_receive",
                        phase="same_provider_receive",
                    )
                )
                if receive_result.success:
                    self._save_task_record(
                        source_type=source_type,
                        provider=provider,
                        source_identity=source_identity,
                        source_path=source_path,
                        target_cid=target_cid,
                        target_type=target_type,
                        transfer_mode=TransferMode.SAME_PROVIDER_RECEIVE,
                        material_mode=material.mode,
                        source_stage=material.source_stage,
                        status=TaskStatus.SUCCESS,
                    )
                    return TransferUsecaseResult(True, TransferMode.SAME_PROVIDER_RECEIVE, tuple(attempts))
                continue
            if action.name == "direct_link_only":
                # 直链可用但未在目标侧落地文件：记为可观测尝试，绝不当作转存成功。
                attempts.append(
                    TransferAttemptRecord(
                        TransferMode.DIRECT_LINK_ONLY,
                        "DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED",
                        "direct link is available but no target file was created",
                        material.mode,
                        material.source_stage,
                        "direct_link_only",
                        phase="direct_link_only",
                    )
                )
                continue
            if action.name == "upload_fallback":
                gate_b = self._upload_fallback_confirm_gate(material, options, attempts)
                if gate_b is not None:
                    return gate_b
                await _emit_progress(progress_sink, TaskStatus.UPLOADING, 0, material.size)
                fallback_result = await self._upload_fallback(
                    source_identity,
                    reader,
                    target_cid,
                    file_name=material.name,
                    file_size=material.size,
                    file_sha1=material.full_sha1,
                    target_type=target_type,
                    progress_sink=_byte_progress_sink(progress_sink, TaskStatus.UPLOADING),
                )
                attempts.append(
                    TransferAttemptRecord(
                        TransferMode.RAPID_THEN_UPLOAD,
                        fallback_result.error_code,
                        fallback_result.error_message,
                        material.mode,
                        material.source_stage,
                        "upload_fallback",
                        phase="upload_fallback",
                    )
                )
                if fallback_result.success:
                    self._save_task_record(
                        source_type=source_type,
                        provider=provider,
                        source_identity=source_identity,
                        source_path=source_path,
                        target_cid=target_cid,
                        target_type=target_type,
                        transfer_mode=TransferMode.RAPID_THEN_UPLOAD,
                        material_mode=material.mode,
                        source_stage=material.source_stage,
                        status=TaskStatus.SUCCESS,
                    )
                    return TransferUsecaseResult(True, TransferMode.RAPID_THEN_UPLOAD, tuple(attempts))
                # 上传兜底是计划中的终止动作；失败时必须把真实错误继续向上传递，
                # 不能让调用方退回到第一次秒传失败（通常是 TARGET_RAPID_MISS）。
                self._save_task_record(
                    source_type=source_type,
                    provider=provider,
                    source_identity=source_identity,
                    source_path=source_path,
                    target_cid=target_cid,
                    target_type=target_type,
                    transfer_mode=TransferMode.REJECT,
                    material_mode=material.mode,
                    source_stage=material.source_stage,
                    status=TaskStatus.FAILED,
                    error_code=fallback_result.error_code or "UPLOAD_FALLBACK_FAILED",
                    error_message=fallback_result.error_message,
                )
                return TransferUsecaseResult(
                    False,
                    TransferMode.REJECT,
                    tuple(attempts),
                    fallback_result.error_code or "UPLOAD_FALLBACK_FAILED",
                    fallback_result.error_message,
                )
        return None

    def _same_provider_candidate_from_source(self, source: SourceObject) -> SameProviderReceiveCandidate | None:
        raw = source.provider_metadata.raw
        file_id = source.provider_metadata.file_id or raw.get("file_id") or raw.get("fid") or raw.get("id")
        share_code = raw.get("share_code") or raw.get("share_id")
        if not file_id or not share_code:
            return None
        return SameProviderReceiveCandidate(
            provider=source.provider,
            share_code=share_code,
            receive_code=raw.get("receive_code"),
            snap_id=raw.get("snap_id"),
            cid=raw.get("cid"),
            file_id=file_id,
            name=source.name,
            size=source.size,
        )

    async def _resolve_material(
        self,
        source: SourceObject,
        reader: RangeReader | None,
        source_stage: SourceStage,
        options: EffectiveRapidOptions | None,
        *,
        target_type: TargetType,
        progress_sink: StageProgressSink | None = None,
    ) -> RapidMaterial:
        from services.netdisk_rapid.material_resolver import RapidMaterialResolver
        from services.netdisk_rapid.target_capabilities import TargetCapabilityRegistry

        if options is None and not isinstance(self.material_resolver, RapidMaterialResolver):
            return await maybe_await(self.material_resolver.resolve_from_source(source, reader, source_stage))
        allow_hybrid_hash = options.allow_hybrid_hash if options is not None else bool(getattr(self.material_resolver, "allow_hybrid_hash", False))
        hybrid_max_bytes = options.hybrid_max_bytes if options is not None else int(getattr(self.material_resolver, "hybrid_max_bytes", 0))
        resolver = RapidMaterialResolver(
            allow_hybrid_hash=allow_hybrid_hash,
            hybrid_max_bytes=hybrid_max_bytes,
            preid_size=int(getattr(self.material_resolver, "preid_size", 128 * 1024)),
            chunk_size=int(getattr(self.material_resolver, "chunk_size", 1024 * 1024)),
            target_capabilities=TargetCapabilityRegistry.default(),
            target_type=target_type,
        )
        return await resolver.resolve_from_source(
            source,
            reader,
            source_stage,
            progress_sink=_byte_progress_sink(progress_sink, TaskStatus.HASHING),
        )

    def _can_upload_fallback(self, size: int, options: EffectiveRapidOptions | None) -> bool:
        if options is None:
            return self.upload_policy.can_upload(size)
        if options.allow_upload_fallback is not True:
            return False
        if type(size) is not int or type(options.upload_fallback_max_bytes) is not int:
            return False
        return 0 <= size <= options.upload_fallback_max_bytes

    async def _upload_fallback(
        self,
        source_identity: str,
        reader: RangeReader | None,
        target_cid: str,
        *,
        file_name: str,
        file_size: int,
        file_sha1: str | None,
        target_type: TargetType,
        progress_sink: ByteProgressSink | None = None,
    ) -> RapidUploadResult:
        if not _upload_accepts_metadata(self.uploader.upload):
            return await maybe_await(self.uploader.upload(source_identity, reader, target_cid))
        kwargs: dict[str, object] = {
            "file_name": file_name,
            "file_size": file_size,
            "target_type": target_type,
        }
        if _callable_accepts_keyword(self.uploader.upload, "file_sha1"):
            kwargs["file_sha1"] = file_sha1
        if progress_sink is not None and _callable_accepts_keyword(self.uploader.upload, "progress_sink"):
            kwargs["progress_sink"] = progress_sink
        return await maybe_await(
            self.uploader.upload(
                source_identity,
                reader,
                target_cid,
                **kwargs,
            )
        )

    async def _preflight_reader(
        self,
        source: SourceObject,
        reader: RangeReader | None,
    ) -> tuple[SourceObject, RangeReader | None, _PreflightFailure | None]:
        result = await maybe_await(self.preflight.check(reader))
        if result.ok and result.range_supported:
            return source, reader, None
        first_error_code = result.error_code or "SOURCE_RANGE_UNAVAILABLE"
        refreshed = await maybe_await(self.openlist_fallback.refresh_source_link(source))
        if refreshed.source.link_url is not None:
            self.store.save_link(refreshed.source.identity, refreshed.source.link_url, refreshed.source.link_headers)
        refreshed_result = await maybe_await(self.preflight.check(refreshed.range_reader))
        if refreshed_result.ok and refreshed_result.range_supported:
            return refreshed.source, refreshed.range_reader, None
        error_code = refreshed_result.error_code or first_error_code
        return refreshed.source, None, _PreflightFailure(refreshed.source, error_code, "source preflight failed")

    async def _preflight_native_reader(
        self,
        source: SourceObject | None,
        reader: RangeReader | None,
    ) -> tuple[RangeReader | None, _PreflightFailure | None]:
        if source is not None:
            _source, refreshed_reader, failure = await self._preflight_reader(source, reader)
            return refreshed_reader, failure
        result = await maybe_await(self.preflight.check(reader))
        if result.ok and result.range_supported:
            return reader, None
        return None, _PreflightFailure(None, result.error_code or "SOURCE_RANGE_UNAVAILABLE", "native source preflight failed")

    def _receive_identity(self, provider: str, share_id: str, file_id: str, size: int) -> str:
        return f"native:{provider}:{share_id}:{file_id}:{size}"

    def _native_source_identity(
        self,
        provider: str,
        share_id: str,
        source: SourceObject | None,
        material: RapidMaterial | None,
    ) -> str:
        if source is not None:
            return source.identity
        size = material.size if material is not None else 0
        sha1 = material.full_sha1 if material is not None and material.full_sha1 is not None else "unknown"
        return f"native:{provider}:{share_id}:{sha1}:{size}"

    def _save_material_if_ready(self, source: SourceObject, material: RapidMaterial) -> None:
        if material.full_sha1 is None or material.preid is None:
            return
        self.store.save_material(
            source.identity,
            material.size,
            material.reason,
            full_sha1=material.full_sha1,
            preid=material.preid,
            source_stage=material.source_stage,
        )

    def _save_task_for_source(
        self,
        source: SourceObject,
        target_cid: str,
        target_type: TargetType,
        material: RapidMaterial,
        transfer_mode: TransferMode,
        status: TaskStatus,
        source_type: SourceType,
    ) -> None:
        self._save_task_record(
            source_type=source_type,
            provider=source.provider,
            source_identity=source.identity,
            source_path=source.path,
            target_cid=target_cid,
            target_type=target_type,
            transfer_mode=transfer_mode,
            material_mode=material.mode,
            source_stage=material.source_stage,
            status=status,
            error_code=None if material.mode is not MaterialMode.REJECT else material.reason,
        )

    def _save_task_record(
        self,
        *,
        source_type: SourceType,
        provider: str,
        source_identity: str,
        source_path: str,
        target_cid: str,
        target_type: TargetType,
        transfer_mode: TransferMode,
        material_mode: MaterialMode,
        source_stage: SourceStage,
        status: TaskStatus,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        task_id = f"netdisk-rapid-{next(self._task_seq)}"
        self.store.save_task(
            TransferTaskRecord(
                task_id=task_id,
                source_type=source_type,
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                target_type=target_type,
                target_cid=target_cid,
                transfer_mode=transfer_mode,
                material_mode=material_mode,
                source_stage=source_stage,
                status=status,
                created_at=now,
                updated_at=now,
                error_code=error_code,
                error_message=error_message,
            )
        )
