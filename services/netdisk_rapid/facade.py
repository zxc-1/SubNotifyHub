from __future__ import annotations

from typing import Literal

from services.netdisk_rapid.models import RapidBatchSubmitReceipt, RapidBatchView, RapidSubmitReceipt, RapidTaskView
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListCapabilityGateway
from services.netdisk_rapid.options import RapidBatchOptions, RapidOptions
from services.netdisk_rapid.task_service import _identity

TargetType = Literal["115_normal", "115_open"]


class NetdiskRapidFacade:
    def __init__(self, task_service, capability_gateway: OpenListCapabilityGateway) -> None:
        self.task_service = task_service
        self.capability_gateway = capability_gateway

    async def get_openlist_capabilities(self, *, refresh: bool = False) -> OpenListCapabilities:
        return await self.capability_gateway.get_capabilities(refresh=refresh)

    async def submit_share(self, *, raw_url: str, password: str | None, target_cid: str, target_type: TargetType, options: RapidOptions) -> RapidSubmitReceipt:
        return await self.task_service.submit_share(raw_url=raw_url, password=password, target_cid=target_cid, target_type=target_type, options=options)

    async def submit_openlist_path(self, *, path: str, target_cid: str, target_type: TargetType, options: RapidOptions) -> RapidSubmitReceipt:
        return await self.task_service.submit_openlist_path(path=path, target_cid=target_cid, target_type=target_type, options=options)

    async def submit_openlist_share(
        self,
        *,
        share_id: str,
        password: str | None,
        entry_path: str | None,
        target_cid: str,
        target_type: TargetType,
        options: RapidOptions,
    ) -> RapidSubmitReceipt:
        return await self.task_service.submit_openlist_share(
            share_id=share_id,
            password=password,
            entry_path=entry_path,
            target_cid=target_cid,
            target_type=target_type,
            options=options,
        )

    async def submit_openlist_directory(self, *, path: str, target_cid: str, target_type: TargetType, options: RapidBatchOptions) -> RapidBatchSubmitReceipt:
        return await self.task_service.submit_openlist_directory(path=path, target_cid=target_cid, target_type=target_type, options=options)

    async def submit_multi_target(
        self,
        *,
        source_type: str,
        source_path: str,
        targets: list[tuple[TargetType, str]],
        options: RapidOptions,
        share_id: str | None = None,
        password: str | None = None,
        entry_path: str | None = None,
    ) -> RapidBatchSubmitReceipt:
        if source_type == "openlist_share":
            path = entry_path or str(share_id)
            source_identity = _identity("openlist:share", f"{share_id}:{path}")
            source_path = path
            source_share_id = share_id
            source_password = password
        else:
            source_identity = _identity("openlist:path", source_path)
            source_share_id = None
            source_password = None
        return await self.task_service.submit_multi_target(
            source_type=source_type,
            source_path=source_path,
            provider="openlist",
            source_identity=source_identity,
            targets=targets,
            options=options,
            source_share_id=source_share_id,
            source_password=source_password,
        )

    async def get_task(self, task_id: str) -> RapidTaskView:
        return await self.task_service.get_task(task_id)

    async def list_attempts(self, task_id: str):
        return await self.task_service.list_attempts(task_id)

    async def list_tasks(self, *, limit: int, cursor: str | None = None, status: str | None = None) -> tuple[RapidTaskView, ...]:
        return await self.task_service.list_tasks(limit=limit, cursor=cursor, status=status)

    async def list_task_page(self, *, limit: int, cursor: str | None = None, status: str | None = None):
        return await self.task_service.list_task_page(limit=limit, cursor=cursor, status=status)

    async def retry_task(self, task_id: str) -> RapidSubmitReceipt:
        return await self.task_service.retry_task(task_id)

    async def cancel_task(self, task_id: str) -> RapidTaskView:
        return await self.task_service.cancel_task(task_id)

    async def get_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.get_batch(batch_id)

    async def retry_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.retry_batch(batch_id)

    async def cancel_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.cancel_batch(batch_id)
