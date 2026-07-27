from __future__ import annotations

import uuid
from typing import Literal

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidBatchSubmitReceipt, RapidBatchView, RapidShareListing, RapidSubmitReceipt, RapidTaskView
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListCapabilityGateway
from services.netdisk_rapid.options import RapidBatchOptions
from services.netdisk_rapid.task_service import _identity

TargetType = Literal["115_normal", "115_open"]


class NetdiskRapidFacade:
    def __init__(self, task_service, capability_gateway: OpenListCapabilityGateway, *, share_lister=None) -> None:
        self.task_service = task_service
        self.capability_gateway = capability_gateway
        self.share_lister = share_lister

    async def get_openlist_capabilities(self, *, refresh: bool = False) -> OpenListCapabilities:
        return await self.capability_gateway.get_capabilities(refresh=refresh)

    async def probe_share(self, *, raw_url: str, password: str | None, cid: str = "0") -> RapidShareListing:
        """只列出分享内某一层的全部内容，不建正式任务、不真传。供 TG 选择清单/钻入。"""
        if self.share_lister is None:
            raise NetdiskRapidError("NETDISK_RAPID_RUNTIME_UNAVAILABLE", "秒传运行时未就绪，请检查 Rapid 配置和启动状态")
        return await self.share_lister.list_share(raw_url, password, cid=cid)

    async def submit_selection(
        self,
        *,
        raw_url: str,
        password: str | None,
        refs: list[str],
        target_cid: str,
        target_type: TargetType,
    ) -> list[RapidSubmitReceipt]:
        """提交多文件选择清单里勾选的条目，按来源机制分派，逐文件建真任务（秒传到目标 115）。

        - dynamic（百度/123/天翼/迅雷/PikPak）：ref 是挂载内 OpenList 路径，先用任务级长租约
          续住挂载（探测是短租约），再对每个路径 submit_openlist_path。
        - bridge（夸克/UC）：ref 是分享内 fid，经 save_selection 转存到临时挂载→拿到 OpenList
          路径→submit_openlist_path。
        """
        if self.share_lister is None:
            raise NetdiskRapidError("NETDISK_RAPID_RUNTIME_UNAVAILABLE", "秒传运行时未就绪，请检查 Rapid 配置和启动状态")
        selected = [str(ref) for ref in (refs or []) if str(ref).strip()]
        if not selected:
            raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "没有可提交的选中项")
        detected = self.share_lister.detect(raw_url, password)

        bridge = self.share_lister.bridge_for(detected)
        if bridge is not None:
            # Repeated submissions of the same share must not reuse a provider-side
            # temporary folder while the previous save/delete task is still settling.
            selection_owner_id = f"selection:{detected.provider}:{uuid.uuid4().hex}"
            saved = await bridge.save_selection(detected, refs=selected, owner_id=selection_owner_id)
            receipts: list[RapidSubmitReceipt] = []
            try:
                for path in saved.paths:
                    receipts.append(
                        await self.task_service.submit_owned_openlist_path(
                            path=path,
                            target_cid=target_cid,
                            target_type=target_type,
                            owned_temp_resource_id=saved.resource_id,
                            source_temp_resource_version=saved.lifecycle_version or 0,
                        )
                    )
            finally:
                await bridge.release_selection_hold(saved.resource_id, saved.lifecycle_version or 0)
            return receipts

        # dynamic：ref 即挂载内 OpenList 路径。
        paths = [ref for ref in selected if ref.startswith("/")]
        if not paths:
            raise NetdiskRapidError("SOURCE_TYPE_UNSUPPORTED", "选中项不是可提交的挂载路径")
        temporary = await self.share_lister.hold_mount(detected)
        if temporary is None:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "dynamic OpenList selection resource is unavailable",
            )
        receipts = []
        try:
            resource_id = str(temporary.resource_id)
            for path in paths:
                receipts.append(
                    await self.task_service.submit_managed_openlist_path(
                        path=path,
                        target_cid=target_cid,
                        target_type=target_type,
                        source_temp_resource_id=resource_id,
                        source_temp_resource_version=temporary.lifecycle_version,
                        provider=detected.provider,
                        source_share_id=detected.share_id,
                        source_password=detected.password,
                    )
                )
        finally:
            await self.share_lister.release_mount(detected, temporary)
        return receipts

    async def preview_bridge_selection(self, *, raw_url: str, password: str | None, refs: list[str]) -> tuple[int, int]:
        """bridge（夸克/UC）整传/多选提交前只读预览：递归展开选中项，返回 (文件数, 总字节数)。

        非 bridge 来源（无 share_lister 或非桥接）返回 (0, 0)，调用方按「无法预览」处理。
        """
        if self.share_lister is None:
            return 0, 0
        detected = self.share_lister.detect(raw_url, password)
        bridge = self.share_lister.bridge_for(detected)
        if bridge is None:
            return 0, 0
        selected = [str(ref) for ref in (refs or []) if str(ref).strip()]
        if not selected:
            return 0, 0
        return await bridge.preview_selection(detected, refs=selected)

    async def preview_dynamic_directory(self, *, raw_url: str, password: str | None, path: str) -> tuple[int, int, bool]:
        """dynamic（百度/123/天翼/迅雷/PikPak）整传提交前只读递归预览：返回 (文件数, 总字节数, 是否截断)。

        非 dynamic 来源（无 share_lister 或非动态挂载）返回 (0, 0, False)，调用方按「无法预览」处理。
        """
        if self.share_lister is None:
            return 0, 0, False
        detected = self.share_lister.detect(raw_url, password)
        if not self.share_lister.is_dynamic(detected):
            return 0, 0, False
        return await self.share_lister.preview_dynamic_directory(detected, path=path)

    async def submit_share(self, *, raw_url: str, password: str | None, target_cid: str, target_type: TargetType) -> RapidSubmitReceipt:
        return await self.task_service.submit_share(raw_url=raw_url, password=password, target_cid=target_cid, target_type=target_type)

    async def submit_openlist_path(self, *, path: str, target_cid: str, target_type: TargetType) -> RapidSubmitReceipt:
        return await self.task_service.submit_openlist_path(path=path, target_cid=target_cid, target_type=target_type)

    async def submit_openlist_share(
        self,
        *,
        share_id: str,
        password: str | None,
        entry_path: str | None,
        target_cid: str,
        target_type: TargetType,
    ) -> RapidSubmitReceipt:
        return await self.task_service.submit_openlist_share(
            share_id=share_id,
            password=password,
            entry_path=entry_path,
            target_cid=target_cid,
            target_type=target_type,
        )

    async def submit_openlist_directory(self, *, path: str, target_cid: str, target_type: TargetType, options: RapidBatchOptions) -> RapidBatchSubmitReceipt:
        return await self.task_service.submit_openlist_directory(path=path, target_cid=target_cid, target_type=target_type, options=options)

    async def submit_dynamic_directory(
        self,
        *,
        raw_url: str,
        password: str | None,
        path: str,
        target_cid: str,
        target_type: TargetType,
        options: RapidBatchOptions,
    ) -> RapidBatchSubmitReceipt:
        if self.share_lister is None:
            raise NetdiskRapidError(
                "NETDISK_RAPID_RUNTIME_UNAVAILABLE",
                "秒传运行时未就绪，请检查 Rapid 配置和启动状态",
            )
        detected = self.share_lister.detect(raw_url, password)
        if not self.share_lister.is_dynamic(detected):
            raise NetdiskRapidError("SOURCE_TYPE_UNSUPPORTED", "分享来源不使用动态挂载")
        temporary = await self.share_lister.hold_mount(detected)
        if temporary is None:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "dynamic OpenList directory resource is unavailable",
            )
        try:
            return await self.task_service.submit_managed_openlist_directory(
                path=path,
                target_cid=target_cid,
                target_type=target_type,
                options=options,
                provider=detected.provider,
                source_temp_resource_id=str(temporary.resource_id),
                source_temp_resource_version=temporary.lifecycle_version,
            )
        finally:
            await self.share_lister.release_mount(detected, temporary)

    async def submit_multi_target(
        self,
        *,
        source_type: str,
        source_path: str,
        targets: list[tuple[TargetType, str]],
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

    async def delete_task(self, task_id: str) -> str:
        return await self.task_service.delete_task(task_id)

    async def retry_task(self, task_id: str) -> RapidSubmitReceipt:
        return await self.task_service.retry_task(task_id)

    async def confirm_task(self, task_id: str) -> RapidSubmitReceipt:
        return await self.task_service.confirm_task(task_id)

    async def cancel_task(self, task_id: str) -> RapidTaskView:
        return await self.task_service.cancel_task(task_id)

    async def get_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.get_batch(batch_id)

    async def retry_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.retry_batch(batch_id)

    async def cancel_batch(self, batch_id: str) -> RapidBatchView:
        return await self.task_service.cancel_batch(batch_id)
