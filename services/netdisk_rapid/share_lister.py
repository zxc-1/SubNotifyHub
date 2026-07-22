from __future__ import annotations

from typing import Any

from services.netdisk_rapid.models import DetectedShare, RapidShareListing, ShareInput


class RapidShareLister:
    """按 provider 把分享链接路由到对应的“列全部内容”能力，供 TG 选择清单/钻入使用。

    三套机制：
    - native（115）：`_RuntimePan115ShareInspectClient.list_share_entries(share_id, rc, cid=...)`
    - bridge（夸克/UC）：`QuarkShareBridge.list_share_entries(detected, parent_fid=...)`
    - dynamic（百度/123/天翼/迅雷/PikPak）：`DynamicOpenListStorageManager.list_level(detected, owner_id, path=...)`

    只“列”不建正式任务、不真传；dynamic 路径会复用临时挂载（不重复 create）。
    """

    def __init__(
        self,
        *,
        detector: Any,
        native_listers: dict[str, Any],
        provider_bridges: dict[str, Any],
        dynamic_manager: Any,
    ) -> None:
        self.detector = detector
        self.native_listers = dict(native_listers)
        self.provider_bridges = dict(provider_bridges)
        self.dynamic_manager = dynamic_manager

    def detect(self, raw_url: str, password: str | None) -> DetectedShare:
        return self.detector.detect(ShareInput(raw_url=str(raw_url or "").strip(), password=password))

    def is_dynamic(self, detected: DetectedShare) -> bool:
        """dynamic 来源（百度/123/天翼/迅雷/PikPak）：ref 是挂载内 OpenList 路径，可逐文件提交。

        native（115）/bridge（夸克/UC）的 ref 是 provider fid，不能直接作 openlist_path，返回 False。
        """
        provider = detected.provider
        return provider not in self.native_listers and provider not in self.provider_bridges

    def is_bridge(self, detected: DetectedShare) -> bool:
        """bridge 来源（夸克/UC）：选中 fid 先 save 到临时挂载再收敛为 openlist_path 逐文件传。"""
        return detected.provider in self.provider_bridges

    def is_native(self, detected: DetectedShare) -> bool:
        """native 来源（115）：选中 file_id 走 115→115 share/receive 同盘转存。"""
        return detected.provider in self.native_listers

    def bridge_for(self, detected: DetectedShare) -> Any | None:
        """quark/uc 桥接：ref 是分享内 fid，需 save_selection 转存到挂载后才能传。"""
        return self.provider_bridges.get(detected.provider)

    def native_for(self, detected: DetectedShare) -> Any | None:
        """115 原生：ref 是分享内 file_id，走 share/receive 同盘批量转存。"""
        return self.native_listers.get(detected.provider)

    async def preview_dynamic_directory(self, detected: DetectedShare, *, path: str, max_entries: int = 5000) -> tuple[int, int, bool]:
        """dynamic（百度/123/天翼/迅雷/PikPak）整传前只读递归预览：展开挂载内目录，返回 (文件数, 总字节数, 是否截断)。

        复用探测挂载（短租约），不建任务、不真传。非 dynamic 来源无此路径，调用方不应到达。
        """
        return await self.dynamic_manager.preview_directory(
            detected,
            owner_id=f"probe:{detected.provider}:{detected.share_id}",
            path=path,
            max_entries=max_entries,
        )

    async def hold_mount(self, detected: DetectedShare) -> None:
        """提交选中文件前，用任务级（长）owner 租约 acquire 挂载，覆盖传输时长。

        探测阶段用的是短租约（probe_owner_lease_seconds，默认 300s），传输可能更久；
        这里用默认长租约续住同一挂载，避免传输中途挂载被清理服务回收（M2 相关）。
        非 dynamic 来源无挂载，空操作。
        """
        if not self.is_dynamic(detected):
            return
        await self.dynamic_manager.acquire(detected, owner_id=f"selection:{detected.provider}:{detected.share_id}")

    async def list_share(self, raw_url: str, password: str | None, *, cid: str = "0") -> RapidShareListing:
        detected = self.detect(raw_url, password)
        return await self.list_detected(detected, cid=cid)

    async def list_detected(self, detected: DetectedShare, *, cid: str = "0") -> RapidShareListing:
        native = self.native_listers.get(detected.provider)
        if native is not None:
            return await native.list_share_entries(detected.share_id, detected.password, cid=str(cid or "0"))
        bridge = self.provider_bridges.get(detected.provider)
        if bridge is not None:
            return await bridge.list_share_entries(detected, parent_fid=str(cid or "0"))
        # dynamic 路径的层级用挂载内的真实路径表示；cid=="0"/空 视为挂载根（path=None）。
        level_path = str(cid or "").strip()
        level = await self.dynamic_manager.list_level(
            detected,
            owner_id=f"probe:{detected.provider}:{detected.share_id}",
            path=level_path if level_path and level_path != "0" else None,
        )
        return level.listing
