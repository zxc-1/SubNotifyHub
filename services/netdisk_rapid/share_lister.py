from __future__ import annotations

import posixpath
from contextlib import aclosing
from dataclasses import replace
from typing import Any

from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RapidShareListing, ShareInput
from services.netdisk_rapid.native.models import SourceLocator
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.provider_registry import connection_provider_id


class RapidShareLister:
    """按 provider 把分享链接路由到对应的“列全部内容”能力，供 TG 选择清单/钻入使用。

    两套机制：
    - bridge（夸克/UC）：`QuarkShareBridge.list_share_entries(detected, parent_fid=...)`
    - dynamic（百度/123/天翼/迅雷/PikPak）：`DynamicOpenListStorageManager.list_level(detected, owner_id, path=...)`

    只“列”不建正式任务、不真传；dynamic 路径会复用临时挂载（不重复 create）。
    """

    def __init__(
        self,
        *,
        detector: Any,
        provider_bridges: dict[str, Any],
        dynamic_manager: Any,
        native_registry: NativeProviderRegistry | None = None,
    ) -> None:
        self.detector = detector
        self.provider_bridges = dict(provider_bridges)
        self.dynamic_manager = dynamic_manager
        self.native_registry = native_registry or NativeProviderRegistry()
        self._native_entry_paths: dict[tuple[str, str, str], str] = {}

    def _entry_key(self, detected: DetectedShare, entry_ref: str) -> tuple[str, str, str]:
        return connection_provider_id(detected.provider), detected.resource_identity, entry_ref

    def detect(self, raw_url: str, password: str | None) -> DetectedShare:
        return self.detector.detect(ShareInput(raw_url=str(raw_url or "").strip(), password=password))

    def is_dynamic(self, detected: DetectedShare) -> bool:
        """dynamic 来源（百度/123/天翼/迅雷/PikPak）：ref 是挂载内 OpenList 路径，可逐文件提交。

        bridge（夸克/UC）的 ref 是 provider fid，不能直接作 openlist_path，返回 False。
        """
        return not detected.root_entry_ref and not self.is_native(detected) and detected.provider not in self.provider_bridges

    def is_bridge(self, detected: DetectedShare) -> bool:
        """bridge 来源（夸克/UC）：选中 fid 先 save 到临时挂载再收敛为 openlist_path 逐文件传。"""
        return not self.is_native(detected) and detected.provider in self.provider_bridges

    def is_native(self, detected: DetectedShare) -> bool:
        return self.native_registry.get(connection_provider_id(detected.provider)) is not None

    def bridge_for(self, detected: DetectedShare) -> Any | None:
        """quark/uc 桥接：ref 是分享内 fid，需 save_selection 转存到挂载后才能传。"""
        return self.provider_bridges.get(detected.provider)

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

    async def hold_mount(self, detected: DetectedShare) -> object | None:
        """提交选中文件前，用任务级（长）owner 租约 acquire 挂载，覆盖传输时长。

        探测阶段用的是短租约（probe_owner_lease_seconds，默认 300s），传输可能更久；
        这里用默认长租约续住同一挂载，避免传输中途挂载被清理服务回收（M2 相关）。
        非 dynamic 来源无挂载，空操作。
        """
        if not self.is_dynamic(detected):
            return None
        lease = await self.dynamic_manager.acquire(
            detected,
            owner_id=self._selection_owner_id(detected),
        )
        return lease.temporary

    async def release_mount(self, detected: DetectedShare, temporary: object) -> None:
        if not self.is_dynamic(detected):
            return
        resource_id = getattr(temporary, "resource_id", None)
        lifecycle_version = getattr(temporary, "lifecycle_version", None)
        if not isinstance(resource_id, str) or not isinstance(lifecycle_version, int):
            return
        await self.dynamic_manager.release(
            resource_id,
            self._selection_owner_id(detected),
            lifecycle_version,
        )

    @staticmethod
    def _selection_owner_id(detected: DetectedShare) -> str:
        return f"selection:{detected.provider}:{detected.share_id}"

    async def list_share(self, raw_url: str, password: str | None, *, cid: str = "0") -> RapidShareListing:
        detected = self.detect(raw_url, password)
        return await self.list_detected(detected, cid=cid)

    async def list_detected(self, detected: DetectedShare, *, cid: str = "0") -> RapidShareListing:
        native = self.native_registry.get(connection_provider_id(detected.provider))
        if native is not None and hasattr(native, "list_share"):
            parent_ref = str(cid or "").strip()
            root = not parent_ref or parent_ref == "0" or parent_ref == detected.root_entry_ref
            parent_path = "/" if root else self._native_entry_paths.get(self._entry_key(detected, parent_ref))
            if detected.root_entry_ref and parent_path is None:
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection parent locator is unavailable")
            secret = ShareAccessSecret(password=detected.password)
            safe_share = replace(detected, password=None)
            access = secret if secret.password is not None else None
            if detected.root_entry_ref and not root:
                preview = await native.preview_selection(safe_share, entry_refs=(parent_ref,), recursive=False, access_secret=access)
                if preview.file_count:
                    raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection parent is not a directory")
            listing = await native.list_share(
                safe_share,
                parent_ref=None if root else parent_ref,
                access_secret=access,
            )
            if parent_path is None:
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection parent locator is unavailable")
            if root and detected.root_entry_ref:
                self._native_entry_paths[self._entry_key(detected, detected.root_entry_ref)] = parent_path
            for entry in listing.entries:
                path = _native_child_path(parent_path, entry.name)
                self._native_entry_paths[self._entry_key(detected, str(entry.ref))] = path
            return listing
        if detected.root_entry_ref:
            raise NetdiskRapidError("SHARE_READONLY_LISTING_UNAVAILABLE", "native scoped share listing is unavailable")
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

    async def iter_native_pages(self, detected: DetectedShare, *, cid: str, parent_path: str):
        provider_id = connection_provider_id(detected.provider)
        provider = self.native_registry.get(provider_id)
        iterator = getattr(provider, "iter_share_pages", None)
        if not callable(iterator):
            raise NetdiskRapidError("SHARE_READONLY_LISTING_UNAVAILABLE", "native share paging is unavailable")
        secret = ShareAccessSecret(password=detected.password) if detected.password is not None else None
        count = 0
        total = None
        async with aclosing(iterator(replace(detected, password=None), parent_ref=None if cid == "0" else cid, access_secret=secret)) as pages:
            async for page in pages:
                if total is None:
                    total = page.total
                count += len(page.entries)
                if total is not None and count > total:
                    raise NetdiskRapidError("SHARE_PAGINATION_INCOMPLETE", "native share listing exceeds the advertised count")
                rows = []
                for entry in page.entries:
                    path = _native_child_path(parent_path, entry.name)
                    locator = SourceLocator(provider_id, detected.share_id, entry.ref, path)
                    rows.append((entry, locator))
                complete = page.next_cursor is None and (total is None or count == total)
                yield rows, page.next_cursor, complete

    async def preview_selection(
        self,
        raw_url: str,
        password: str | None,
        *,
        refs: list[str],
        recursive: bool,
    ) -> Any:
        detected = self.detect(raw_url, password)
        provider = self.native_registry.require_source_tree_provider(connection_provider_id(detected.provider))
        selected = tuple(str(ref).strip() for ref in refs if str(ref).strip())
        if not selected:
            raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "没有可预览的选中项")
        safe_share = replace(detected, password=None)
        secret = ShareAccessSecret(password=detected.password)
        return await provider.preview_selection(
            safe_share,
            entry_refs=selected,
            recursive=recursive,
            access_secret=secret if secret.password is not None else None,
        )

    async def expand_selection(
        self,
        locator,
        *,
        cursor: str | None,
        page_size: int,
        password: str | None,
        provider_id: str,
    ) -> Any:
        provider = self.native_registry.require_source_tree_provider(provider_id)
        secret = ShareAccessSecret(password=password)
        return await provider.expand_selection(
            locator,
            cursor=cursor,
            page_size=page_size,
            access_secret=secret if secret.password is not None else None,
        )

    def native_locator_for(self, detected: DetectedShare, entry_ref: str) -> SourceLocator:
        provider_id = connection_provider_id(detected.provider)
        ref = str(entry_ref or "").strip()
        path = self._native_entry_paths.get(self._entry_key(detected, ref))
        if not ref or path is None:
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection locator is unavailable")
        return SourceLocator(provider_id, detected.share_id, ref, path)


def _native_child_path(parent_path: str, name: str) -> str:
    segment = str(name or "").strip()
    if (
        not segment
        or segment in {".", ".."}
        or "/" in segment
        or "\\" in segment
        or any(ord(char) < 32 or ord(char) == 127 for char in segment)
        or len(segment.encode("utf-8")) > 255
    ):
        raise NetdiskRapidError("NATIVE_RESPONSE_INVALID", "native source entry name is invalid")
    return posixpath.join(parent_path.rstrip("/") or "/", segment)
