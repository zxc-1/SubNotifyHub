from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
from services.netdisk_rapid.models import TaskStatus, TransferTaskRecord

_HISTORICAL_TYPES = frozenset({"share_url", "openlist_path", "openlist_share", "dynamic_share"})


class NativeOnlyRouteExecutor:
    """Executor used after the OpenList creation gate has been frozen.

    Historical payloads remain readable for migration and inspection, but no
    new runtime path may recreate their compatibility transport. Native task
    records are delegated without a fallback branch.
    """

    def __init__(self, *, native_executor: Any, task_secret_service: Any | None = None) -> None:
        self.native_executor = native_executor
        self.task_secret_service = task_secret_service

    async def execute(
        self,
        task: TransferTaskRecord,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested,
    ) -> TransferUsecaseResult:
        if task.source_type in _HISTORICAL_TYPES:
            raise NetdiskRapidError("OPENLIST_FROZEN", "legacy OpenList task creation is frozen")
        if task.source_type != "provider_share_entry":
            raise NetdiskRapidError("SOURCE_TYPE_UNSUPPORTED", "unsupported native-only rapid source type")
        if str(getattr(task.route_mode, "value", task.route_mode) or "") != "native_only":
            raise NetdiskRapidError("OPENLIST_FROZEN", "legacy OpenList route is frozen")
        return await maybe_await(
            self.native_executor.execute(
                task,
                progress_sink=progress_sink,
                cancel_requested=cancel_requested,
            )
        )

    async def release_task(self, task: TransferTaskRecord) -> None:
        release_secret = task.source_type in _HISTORICAL_TYPES
        if task.source_type == "provider_share_entry":
            current = await maybe_await(self.native_executor.store.get_task(task.task_id))
            # Failed tasks still need their encrypted share password on retry.
            release_secret = (
                current is not None
                and current.run_no == task.run_no
                and current.status in {TaskStatus.CANCELLED, TaskStatus.CANCEL_REQUESTED, TaskStatus.SUCCESS, TaskStatus.SKIPPED, TaskStatus.CLEANED}
            )
        if release_secret and task.source_secret_ref:
            if self.task_secret_service is None:
                raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "native task secret service is unavailable")
            delete = getattr(self.task_secret_service, "release_for_task" if task.source_type == "provider_share_entry" else "delete", None)
            if not callable(delete):
                raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "historical task secret cleanup is unavailable")
            await maybe_await(delete(current if task.source_type == "provider_share_entry" else task.source_secret_ref))
        release = getattr(self.native_executor, "release_task", None)
        if callable(release):
            await maybe_await(release(task))


class NativeOnlyCapabilityGateway:
    """Fail-closed compatibility boundary for the removed OpenList endpoint."""

    async def get_capabilities(self, *, refresh: bool = False) -> Any:
        del refresh
        raise NetdiskRapidError("OPENLIST_FROZEN", "OpenList capabilities are no longer available")

    async def require_temporary_storage(self, provider: str) -> None:
        del provider
        raise NetdiskRapidError("OPENLIST_FROZEN", "OpenList temporary storage is frozen")


class FrozenLegacyTransport:
    """Fail-closed placeholder for accidental legacy source calls."""

    async def _reject(self, *_args: Any, **_kwargs: Any) -> None:
        raise NetdiskRapidError("OPENLIST_FROZEN", "legacy OpenList transport is frozen")

    def __getattr__(self, _name: str) -> Any:
        return self._reject


__all__ = ["FrozenLegacyTransport", "NativeOnlyCapabilityGateway", "NativeOnlyRouteExecutor"]
