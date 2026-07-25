from __future__ import annotations

import asyncio
import math
import posixpath
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from core.logging import get_biz_logger_adapter
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    OpenListInput,
    ShareInput,
    SourceCapability,
    SourceObject,
    TaskStatus,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.openlist_move_client import OpenListMoveTask
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.usecase import StageProgressSink, TransferUsecaseResult

_MOVE_PROVIDERS = {"quark_share", "uc_share"}
_CANCELLED_STATES = {"canceled", "cancelled"}
_LOGGER = get_biz_logger_adapter(__name__)


@dataclass(frozen=True, slots=True)
class _OwnedSource:
    source: SourceObject
    resource_id: str
    release: Callable[[], Awaitable[None]] | None = None


class OpenListMoveExecutor:
    def __init__(
        self,
        *,
        store: Any,
        detector: Any,
        provider_bridges: dict[str, object],
        openlist_adapter: Any,
        openlist_api: Any,
        target_resolver: Any,
        move_client: Any,
        poll_interval: float = 1.0,
    ) -> None:
        self._store = store
        self._detector = detector
        self._provider_bridges = dict(provider_bridges)
        self._openlist_adapter = openlist_adapter
        self._openlist_api = openlist_api
        self._target_resolver = target_resolver
        self._move_client = move_client
        self._poll_interval = max(0.0, float(poll_interval))

    def can_handle(self, record: TransferTaskRecord) -> bool:
        return bool(record.owned_temp_resource_id) or (record.source_type == "share_url" and record.provider in _MOVE_PROVIDERS)

    async def execute(
        self,
        record: TransferTaskRecord,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        if not self.can_handle(record):
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "task is not eligible for an owned OpenList move")

        if self._is_unresolved_share(record) and not record.openlist_move_confirmed:
            detected, bridge = await self._detect_bridge(record)
            preview = await maybe_await(bridge.inspect_first_file(detected))
            return TransferUsecaseResult(
                success=False,
                transfer_mode=TransferMode.OPENLIST_MOVE,
                pending_reason="openlist_move",
                pending_name=preview.name,
                pending_size=max(0, int(preview.size)),
            )

        owned = await self._resolve_owned_source(record)
        await self._assert_owned(record.task_id, owned.resource_id, owned.source.path)

        task_id = record.openlist_move_task_id
        destination = record.openlist_move_target_path
        initial_task: OpenListMoveTask | None = None
        synchronous = False

        if task_id is not None:
            if not record.openlist_move_source_path or not destination:
                raise NetdiskRapidError("OPENLIST_MOVE_STATE_INVALID", "persisted OpenList move binding is incomplete")
            initial_task = await maybe_await(self._move_client.info(task_id))
        else:
            destination = destination or await maybe_await(self._target_resolver.resolve(record.target_cid))
            submission = await maybe_await(self._move_client.submit(owned.source.path, destination))
            initial_task = submission.task
            task_id = initial_task.task_id if initial_task is not None else None
            synchronous = task_id is None
            await maybe_await(
                self._store.update_task(
                    record.task_id,
                    TransferTaskPatch(
                        transfer_mode=TransferMode.OPENLIST_MOVE,
                        owned_temp_resource_id=owned.resource_id,
                        openlist_move_task_id=task_id,
                        openlist_move_source_path=owned.source.path,
                        openlist_move_target_path=destination,
                        openlist_move_retry_requested=False,
                    ),
                )
            )

        if destination is None:
            raise NetdiskRapidError("OPENLIST_MOVE_STATE_INVALID", "OpenList move destination is missing")

        if synchronous:
            result = await self._verify_success(owned.source, destination)
            if result.success:
                await self._release_after_success(record.task_id, owned)
            return result

        if task_id is None or initial_task is None:
            raise NetdiskRapidError("OPENLIST_MOVE_STATE_INVALID", "OpenList move task binding is missing")

        result = await self._wait_for_terminal(
            record,
            owned,
            destination,
            task_id,
            initial_task,
            progress_sink=progress_sink,
            cancel_requested=cancel_requested,
        )
        if result.success:
            await self._release_after_success(record.task_id, owned)
        return result

    def _is_unresolved_share(self, record: TransferTaskRecord) -> bool:
        return record.source_type == "share_url" and not record.owned_temp_resource_id and not record.openlist_move_task_id

    async def _detect_bridge(self, record: TransferTaskRecord) -> tuple[object, Any]:
        provider_hint = record.provider if record.provider != "unknown" else None
        detected = await maybe_await(self._detector.detect(ShareInput(record.source_path, record.source_password, provider_hint)))
        bridge = self._provider_bridges.get(detected.provider)
        if detected.provider not in _MOVE_PROVIDERS or bridge is None:
            raise NetdiskRapidError("OPENLIST_MOVE_PROVIDER_UNSUPPORTED", "share provider does not support owned OpenList move")
        return detected, bridge

    async def _resolve_owned_source(self, record: TransferTaskRecord) -> _OwnedSource:
        if record.openlist_move_task_id is not None:
            resource_id = self._required_resource_id(record.owned_temp_resource_id)
            path = self._normalized_file_path(record.openlist_move_source_path)
            await self._assert_owned(record.task_id, resource_id, path)
            return _OwnedSource(self._source_from_path(path, record.total_bytes), resource_id)

        if record.owned_temp_resource_id:
            resource_id = self._required_resource_id(record.owned_temp_resource_id)
            path = self._normalized_file_path(record.source_path)
            await self._assert_owned(record.task_id, resource_id, path)
            source = await maybe_await(self._openlist_adapter.object_for_input(OpenListInput("path", path, None, None, None)))
            if source.is_dir or self._normalized_file_path(source.path) != path:
                raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "owned OpenList source is not the expected file")
            return _OwnedSource(source, resource_id)

        detected, bridge = await self._detect_bridge(record)
        fallback = await maybe_await(bridge.resolve(detected, owner_id=record.task_id))
        resource_id = self._required_resource_id(getattr(fallback, "resource_id", None))
        source = fallback.source
        if source.is_dir:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "owned OpenList source must be a file")
        path = self._normalized_file_path(source.path)
        await self._assert_owned(record.task_id, resource_id, path)
        await maybe_await(
            self._store.update_task(
                record.task_id,
                TransferTaskPatch(
                    transfer_mode=TransferMode.OPENLIST_MOVE,
                    owned_temp_resource_id=resource_id,
                    openlist_move_source_path=path,
                ),
            )
        )
        return _OwnedSource(source, resource_id, getattr(fallback, "release", None))

    async def _assert_owned(self, task_id: str, resource_id: str, source_path: str) -> None:
        resource = await maybe_await(self._store.get_temp_resource(resource_id))
        now = datetime.now(UTC)
        if resource is None or resource.resource_type != "provider_saved_share" or resource.expires_at <= now:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "owned temporary resource is unavailable")
        mount_path = self._normalized_directory_path(resource.mount_path)
        path = self._normalized_file_path(source_path)
        if not path.startswith(f"{mount_path}/"):
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "source path is outside the owned temporary resource")
        active = await maybe_await(self._store.has_active_temp_resource_owner(resource_id, task_id, now))
        if active is not True:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "task does not hold the temporary resource lease")

    async def _wait_for_terminal(
        self,
        record: TransferTaskRecord,
        owned: _OwnedSource,
        destination: str,
        task_id: str,
        task: OpenListMoveTask,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        cancel_sent = False
        retry_requested = record.openlist_move_retry_requested
        last_progress: tuple[int, int] | None = None

        while True:
            if task.task_id != task_id:
                raise NetdiskRapidError("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task id changed while polling")

            last_progress = await self._report_progress(
                task,
                owned.source.size or record.total_bytes,
                progress_sink,
                last_progress,
            )

            state = task.state.strip().lower()
            if task.succeeded:
                if retry_requested:
                    await self._clear_retry_request(record.task_id)
                return await self._verify_success(owned.source, destination)

            if task.terminal:
                if retry_requested and state == "failed":
                    await maybe_await(self._move_client.retry(task_id))
                    await self._clear_retry_request(record.task_id)
                    retry_requested = False
                    task = await maybe_await(self._move_client.info(task_id))
                    continue
                if retry_requested:
                    await self._clear_retry_request(record.task_id)
                if cancel_sent or state in _CANCELLED_STATES:
                    return self._failed("OPENLIST_MOVE_CANCELLED", "OpenList move was cancelled")
                return self._failed("OPENLIST_MOVE_TASK_FAILED", task.error or "OpenList move task failed")

            if not cancel_sent and cancel_requested() is True:
                await maybe_await(self._move_client.cancel(task_id))
                cancel_sent = True
                task = await maybe_await(self._move_client.info(task_id))
                continue

            if self._poll_interval:
                await asyncio.sleep(self._poll_interval)
            task = await maybe_await(self._move_client.info(task_id))

    async def _verify_success(self, source: SourceObject, destination: str) -> TransferUsecaseResult:
        target_path = posixpath.join(self._normalized_directory_path(destination), posixpath.basename(self._normalized_file_path(source.path)))
        try:
            target = await maybe_await(self._openlist_api.get_path_item(target_path))
        except NetdiskRapidError:
            return self._failed("OPENLIST_MOVE_TARGET_MISSING", "moved file is not visible at the OpenList target")
        if not isinstance(target, dict) or target.get("is_dir") is not False:
            return self._failed("OPENLIST_MOVE_TARGET_MISSING", "moved file is not visible at the OpenList target")

        try:
            source_item = await maybe_await(self._openlist_api.get_path_item(source.path))
        except NetdiskRapidError:
            source_item = None
        if source_item is not None:
            return self._failed("OPENLIST_MOVE_SOURCE_STILL_PRESENT", "OpenList move source still exists")
        return TransferUsecaseResult(True, TransferMode.OPENLIST_MOVE)

    async def _release_after_success(self, task_id: str, owned: _OwnedSource) -> None:
        if owned.release is not None:
            try:
                await maybe_await(owned.release())
            except Exception as exc:
                _LOGGER.warning(
                    "OpenList 移动已完成，但临时源清理失败；任务仍按成功处理，后台清理服务将按记录重试。建议检查临时资源清理状态。",
                    error=redact_sensitive_text(exc),
                )
        await maybe_await(self._store.release_temp_resource_owner(owned.resource_id, task_id))

    async def _clear_retry_request(self, task_id: str) -> None:
        await maybe_await(self._store.update_task(task_id, TransferTaskPatch(openlist_move_retry_requested=False)))

    @staticmethod
    def _progress(task: OpenListMoveTask, fallback_total: int) -> tuple[int, int]:
        total = max(0, int(task.total_bytes or fallback_total or 0))
        progress = float(task.progress)
        if not math.isfinite(progress):
            progress = 0.0
        progress = min(100.0, max(0.0, progress))
        return min(total, max(0, round(total * progress / 100.0))), total

    async def _report_progress(
        self,
        task: OpenListMoveTask,
        fallback_total: int,
        progress_sink: StageProgressSink | None,
        last_progress: tuple[int, int] | None,
    ) -> tuple[int, int]:
        progress = self._progress(task, fallback_total)
        if progress != last_progress and progress_sink is not None:
            await maybe_await(progress_sink(TaskStatus.MOVING, progress[0], progress[1]))
        return progress

    @staticmethod
    def _failed(code: str, message: object) -> TransferUsecaseResult:
        return TransferUsecaseResult(
            success=False,
            transfer_mode=TransferMode.OPENLIST_MOVE,
            error_code=code,
            error_message=redact_sensitive_text(message),
        )

    @staticmethod
    def _required_resource_id(value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "owned temporary resource identity is missing")
        return value.strip()

    @classmethod
    def _normalized_file_path(cls, value: object) -> str:
        return cls._normalized_path(value, allow_root=False)

    @classmethod
    def _normalized_directory_path(cls, value: object) -> str:
        return cls._normalized_path(value, allow_root=False)

    @staticmethod
    def _normalized_path(value: object, *, allow_root: bool) -> str:
        if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "OpenList move path is invalid")
        if value == "/":
            if allow_root:
                return value
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "OpenList move path is invalid")
        if value.endswith("/") or "\\" in value:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "OpenList move path is invalid")
        segments = value.split("/")[1:]
        if any(segment in {"", ".", ".."} for segment in segments) or posixpath.normpath(value) != value:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "OpenList move path is invalid")
        return value

    @staticmethod
    def _source_from_path(path: str, size: int) -> SourceObject:
        return SourceObject(
            provider="openlist",
            identity=f"openlist-move:{path}",
            path=path,
            name=posixpath.basename(path),
            size=max(0, int(size)),
            is_dir=False,
            capability=SourceCapability(),
        )
