from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, OpenListInput, OpenListMovePreview, RapidShareEntry, RapidShareListing, TemporaryResourceRecord
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResult
from services.netdisk_rapid.quark_share_client import QuarkShareEntry

_SAFE_OWNER_RE = re.compile(r"[^0-9A-Za-z_-]+")


@dataclass(frozen=True)
class QuarkSaveSelectionResult:
    """选中文件/目录转存到临时挂载后的结果：paths 可直接 submit_openlist_path；release 清理临时文件夹。"""

    paths: list[str]
    resource_id: str
    release: Callable[[], Awaitable[None]] | None = None
    lifecycle_version: int | None = None


class QuarkShareBridge:
    def __init__(
        self,
        credential_gateway: Any,
        quark_client: Any,
        openlist_adapter: Any,
        *,
        store: Any | None = None,
        provider_name: str = "quark_share",
        credential_method: str = "get_quark",
        identity_prefix: str = "quark-share",
        display_name: str = "夸克",
        poll_attempts: int = 10,
        poll_interval: float = 0.5,
        selection_lease_seconds: int = 3600,
    ) -> None:
        self.credential_gateway = credential_gateway
        self.quark_client = quark_client
        self.openlist_adapter = openlist_adapter
        self.store = store
        self.provider_name = provider_name
        self.credential_method = credential_method
        self.identity_prefix = identity_prefix
        self.display_name = display_name
        self.poll_attempts = max(1, poll_attempts)
        self.poll_interval = max(0.0, poll_interval)
        # 选中转存临时文件夹的 owner 租约时长：与挂载 TTL 对齐（默认 1h）。传输是 fire-and-forget，
        # 租约保证清理服务在租约有效期内不回收该文件夹（H2：否则传输中途源被删）。
        self.selection_lease_seconds = max(60, int(selection_lease_seconds))

    async def resolve(self, detected: DetectedShare, *, owner_id: str) -> OpenListFallbackResult:
        credential = await self._get_credential()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        entry = await self._first_file(session, credential.cookie)
        folder_name = f"SubNotifyHub-Rapid-{self._safe_owner(owner_id)}"
        resource_id = f"{self.provider_name}-saved-share:{hashlib.sha256(f'{detected.share_id}:{owner_id}'.encode()).hexdigest()[:32]}"
        lease_expires_at = datetime.now(UTC) + timedelta(hours=1)
        resource = TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="provider_saved_share",
            provider=self.provider_name,
            mount_path=f"{credential.mount_path.rstrip('/')}/{folder_name}",
            file_id=None,
            source_identity=f"{self.identity_prefix}:{hashlib.sha256(detected.share_id.encode()).hexdigest()[:24]}",
            expires_at=lease_expires_at,
            cleanup_status="creating",
        )
        folder_fid, committed_resource = await self._create_registered_folder(
            resource,
            owner_id=owner_id,
            folder_name=folder_name,
            cookie=credential.cookie,
        )
        try:
            await self.quark_client.save_entry(session, entry, folder_fid, credential.cookie)
            folder_path = f"{credential.mount_path.rstrip('/')}/{folder_name}"
            await self.openlist_adapter.refresh_directory(credential.mount_path)
            await self.openlist_adapter.refresh_directory(folder_path)
            path = f"{folder_path}/{entry.name}"
            source = await self._poll_source(path)
            identity_hash = hashlib.sha256(f"{detected.share_id}:{entry.fid}:{entry.size}".encode()).hexdigest()[:32]
            source = replace(source, provider=self.provider_name, identity=f"{self.identity_prefix}:{identity_hash}")
            reader = await self.openlist_adapter.range_reader_for(source)
        except BaseException:
            await self._cleanup_temp_folder(
                resource_id,
                folder_fid,
                credential.cookie,
                owner_id=owner_id,
                lifecycle_version=committed_resource.lifecycle_version,
            )
            raise

        released = False

        async def release() -> None:
            nonlocal released
            if released:
                return
            claim_token = await self._claim_cleanup(resource_id, owner_id, committed_resource.lifecycle_version)
            if claim_token is None:
                released = True
                return
            current = await self._get_credential()
            try:
                await self.quark_client.delete_entry(folder_fid, current.cookie)
            except BaseException as exc:
                if self.store is not None:
                    await self.store.mark_temp_cleanup_failed(resource_id, claim_token, str(exc))
                raise
            if self.store is not None:
                await self.store.mark_temp_cleanup_done(resource_id, claim_token)
            released = True

        return OpenListFallbackResult(
            source=source,
            range_reader=reader,
            release=release,
            resource_id=resource_id,
            lifecycle_version=committed_resource.lifecycle_version,
        )

    async def inspect_first_file(self, detected: DetectedShare) -> OpenListMovePreview:
        credential = await self._get_credential()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        entry = await self._first_file(session, credential.cookie)
        return OpenListMovePreview(name=entry.name, size=max(0, int(entry.size)))

    async def list_share_entries(self, detected: DetectedShare, *, parent_fid: str = "0") -> RapidShareListing:
        """列出分享内某一层的全部目录项（不递归），供 TG 选择清单/钻入。"""
        credential = await self._get_credential()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        raw = await self.quark_client.list_entries(session, str(parent_fid or "0"), credential.cookie)
        ordered = sorted(raw, key=lambda item: (item.name.casefold(), item.fid))
        entries = tuple(RapidShareEntry(name=item.name, size=int(item.size), is_dir=bool(item.is_dir), ref=item.fid) for item in ordered)
        return RapidShareListing(entries=entries, total=len(entries))

    async def save_selection(self, detected: DetectedShare, *, refs: list[str], owner_id: str) -> QuarkSaveSelectionResult:
        """把选中的分享条目（文件 fid，或目录 fid 递归展开出的文件）转存到一个临时文件夹，
        返回它们在 OpenList 挂载内的路径列表，供上层逐个 submit_openlist_path 真正只传所选。

        目录 ref 递归展开成其下全部文件（整传语义）。返回的 release 删除临时文件夹回收。
        """
        selected = [str(ref) for ref in (refs or []) if str(ref).strip()]
        if not selected:
            from services.netdisk_rapid.errors import NetdiskRapidError

            raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", f"{self.display_name}未选择任何文件")
        credential = await self._get_credential()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        files = await self._resolve_selected_files(session, credential.cookie, selected)
        if not files:
            from services.netdisk_rapid.errors import NetdiskRapidError

            raise NetdiskRapidError("QUARK_SHARE_NO_FILE", f"{self.display_name}所选项目中没有可处理文件")
        folder_name = f"SubNotifyHub-Rapid-{self._safe_owner(owner_id)}"
        resource_id = f"{self.provider_name}-saved-selection:{hashlib.sha256(f'{detected.share_id}:{owner_id}'.encode()).hexdigest()[:32]}"
        folder_path = f"{credential.mount_path.rstrip('/')}/{folder_name}"
        # H2：登记临时资源并加 owner 租约，覆盖后台 fire-and-forget 传输时长。清理服务见 active
        # owner 会跳过回收，避免逐文件传输尚未完成源目录就被删（dynamic 靠 hold_mount，bridge 之前缺失）。
        lease_expires_at = datetime.now(UTC) + timedelta(seconds=self.selection_lease_seconds)
        resource = TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="provider_saved_share",
            provider=self.provider_name,
            mount_path=folder_path,
            file_id=None,
            source_identity=f"{self.identity_prefix}:{hashlib.sha256(detected.share_id.encode()).hexdigest()[:24]}",
            expires_at=lease_expires_at,
            cleanup_status="creating",
        )
        folder_fid, committed_resource = await self._create_registered_folder(
            resource,
            owner_id=f"selection:{resource_id}",
            folder_name=folder_name,
            cookie=credential.cookie,
        )
        try:
            for entry in files:
                await self.quark_client.save_entry(session, entry, folder_fid, credential.cookie)
            await self.openlist_adapter.refresh_directory(credential.mount_path)
            await self.openlist_adapter.refresh_directory(folder_path)
            paths = [f"{folder_path}/{entry.name}" for entry in files]
        except BaseException:
            await self._cleanup_temp_folder(
                resource_id,
                folder_fid,
                credential.cookie,
                owner_id=f"selection:{resource_id}",
                lifecycle_version=committed_resource.lifecycle_version,
            )
            raise
        return QuarkSaveSelectionResult(
            paths=paths,
            resource_id=resource_id,
            release=self._make_release_callback(
                resource_id,
                folder_fid,
                f"selection:{resource_id}",
                committed_resource.lifecycle_version,
            ),
            lifecycle_version=committed_resource.lifecycle_version,
        )

    async def release_selection_hold(self, resource_id: str, lifecycle_version: int) -> None:
        if self.store is None:
            return
        await self.store.release_temp_resource_owner(
            resource_id,
            f"selection:{resource_id}",
            lifecycle_version,
        )

    async def preview_selection(self, detected: DetectedShare, *, refs: list[str]) -> tuple[int, int]:
        """只读递归展开选中项（文件 fid 或目录 fid），返回 (文件数, 总字节数)，供整传前预览确认。

        复用 save_selection 内部同一套 `_resolve_selected_files` 展开逻辑，保证预览数与实际提交数一致；
        全程只 list_entries，不转存、不建任务、不登记临时资源。
        """
        selected = [str(ref) for ref in (refs or []) if str(ref).strip()]
        if not selected:
            return 0, 0
        credential = await self._get_credential()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        files = await self._resolve_selected_files(session, credential.cookie, selected)
        total_bytes = sum(max(0, int(getattr(entry, "size", 0) or 0)) for entry in files)
        return len(files), total_bytes

    async def _create_registered_folder(
        self,
        resource: TemporaryResourceRecord,
        *,
        owner_id: str,
        folder_name: str,
        cookie: str,
    ) -> tuple[str, TemporaryResourceRecord]:
        claim_token = uuid.uuid4().hex
        if self.store is not None:
            now = datetime.now(UTC)
            reserved = await self.store.reserve_temp_resource_creation(
                resource,
                now,
                now + timedelta(minutes=5),
                claim_token,
            )
            if reserved is None:
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS",
                    "temporary folder creation is already in progress",
                )
        try:
            folder_fid = await self.quark_client.create_folder("0", folder_name, cookie)
        except BaseException:
            if self.store is not None:
                await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
            raise
        if self.store is None:
            return folder_fid, resource
        committed_record = replace(resource, file_id=folder_fid, cleanup_status="pending")
        try:
            committed = await self.store.commit_temp_resource_creation(
                committed_record,
                owner_id,
                resource.expires_at,
                claim_token,
            )
        except BaseException as exc:
            await self._compensate_uncommitted_folder(committed_record, folder_fid, cookie, claim_token, exc)
            raise
        if committed is None:
            error = NetdiskRapidError(
                "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS",
                "temporary folder creation reservation was lost",
            )
            await self._compensate_uncommitted_folder(committed_record, folder_fid, cookie, claim_token, error)
            raise error
        return folder_fid, committed[0]

    async def _compensate_uncommitted_folder(
        self,
        resource: TemporaryResourceRecord,
        folder_fid: str,
        cookie: str,
        claim_token: str,
        original_error: BaseException,
    ) -> None:
        try:
            await self.quark_client.delete_entry(folder_fid, cookie)
        except BaseException as cleanup_error:
            evidence_id = f"{resource.resource_id}:orphan:{hashlib.sha256(claim_token.encode()).hexdigest()[:16]}"
            evidence = replace(
                resource,
                resource_id=evidence_id,
                expires_at=datetime.now(UTC),
                cleanup_status="failed",
                cleanup_attempt_count=1,
                last_error=str(cleanup_error),
            )
            try:
                await self.store.upsert_temp_resource(evidence)
            except BaseException as evidence_error:
                original_error.add_note(f"compensation evidence persistence also failed: {type(evidence_error).__name__}")
        finally:
            try:
                await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
            except BaseException as abandon_error:
                original_error.add_note(f"reservation abandon failed: {type(abandon_error).__name__}")

    async def _cleanup_temp_folder(
        self,
        resource_id: str,
        folder_fid: str,
        cookie: str,
        *,
        owner_id: str,
        lifecycle_version: int,
    ) -> None:
        """转存中途失败时删掉临时文件夹并回写清理状态（不吞主异常，调用方 raise）。"""
        claim_token = await self._claim_cleanup(resource_id, owner_id, lifecycle_version)
        if claim_token is None:
            return
        try:
            await self.quark_client.delete_entry(folder_fid, cookie)
        except BaseException as cleanup_error:
            if self.store is not None:
                await self.store.mark_temp_cleanup_failed(resource_id, claim_token, str(cleanup_error))
        else:
            if self.store is not None:
                await self.store.mark_temp_cleanup_done(resource_id, claim_token)

    def _make_release_callback(
        self,
        resource_id: str,
        folder_fid: str,
        owner_id: str,
        lifecycle_version: int,
    ) -> Callable[[], Awaitable[None]]:
        """构造幂等的 release 回调：删除转存临时文件夹并标记清理完成。"""
        released = False

        async def release() -> None:
            nonlocal released
            if released:
                return
            claim_token = await self._claim_cleanup(resource_id, owner_id, lifecycle_version)
            if claim_token is None:
                released = True
                return
            current = await self._get_credential()
            try:
                await self.quark_client.delete_entry(folder_fid, current.cookie)
            except BaseException as exc:
                if self.store is not None:
                    await self.store.mark_temp_cleanup_failed(resource_id, claim_token, str(exc))
                raise
            if self.store is not None:
                await self.store.mark_temp_cleanup_done(resource_id, claim_token)
            released = True

        return release

    async def _claim_cleanup(self, resource_id: str, owner_id: str, lifecycle_version: int) -> str | None:
        if self.store is None:
            return ""
        now = datetime.now(UTC)
        claimed = await self.store.release_and_claim_temp_resource_cleanup(
            resource_id,
            owner_id,
            now,
            now + timedelta(minutes=5),
            lifecycle_version,
        )
        return claimed.cleanup_claim_token if claimed is not None else None

    async def _resolve_selected_files(self, session: Any, cookie: str, refs: list[str]) -> list[QuarkShareEntry]:
        """把选中的 ref（文件或目录 fid）解析成待转存的文件条目列表；目录递归展开。

        保持 refs 的选择顺序稳定；目录内文件按名排序追加。
        """
        wanted = list(dict.fromkeys(refs))
        files: list[QuarkShareEntry] = []
        seen_fids: set[str] = set()
        # 先按层级列举建立 fid → entry 映射（含目录），从根 BFS 覆盖到选中项所在层。
        for ref in wanted:
            await self._collect_ref_files(session, cookie, ref, files, seen_fids)
        return files

    async def _collect_ref_files(self, session: Any, cookie: str, ref: str, files: list[QuarkShareEntry], seen_fids: set[str]) -> None:
        entry = await self._find_entry(session, cookie, ref)
        if entry is None:
            return
        if not entry.is_dir:
            if entry.fid not in seen_fids:
                seen_fids.add(entry.fid)
                files.append(entry)
            return
        # 目录：递归展开其下全部文件（整传语义）。
        queue = [entry.fid]
        while queue:
            parent = queue.pop(0)
            children = await self.quark_client.list_entries(session, parent, cookie)
            for child in sorted(children, key=lambda item: (item.name.casefold(), item.fid)):
                if child.is_dir:
                    queue.append(child.fid)
                elif child.fid not in seen_fids:
                    seen_fids.add(child.fid)
                    files.append(child)

    async def _find_entry(self, session: Any, cookie: str, ref: str) -> QuarkShareEntry | None:
        """在分享树中按 fid 找到对应条目（BFS，返回含 fid_token 的完整 entry）。"""
        queue = ["0"]
        while queue:
            parent = queue.pop(0)
            entries = await self.quark_client.list_entries(session, parent, cookie)
            for entry in entries:
                if entry.fid == ref:
                    return entry
                if entry.is_dir:
                    queue.append(entry.fid)
        return None

    async def _first_file(self, session: Any, cookie: str) -> QuarkShareEntry:
        queue = ["0"]
        files: list[QuarkShareEntry] = []
        while queue:
            parent = queue.pop(0)
            entries = await self.quark_client.list_entries(session, parent, cookie)
            for entry in sorted(entries, key=lambda item: (item.name.casefold(), item.fid)):
                if entry.is_dir:
                    queue.append(entry.fid)
                else:
                    files.append(entry)
        if not files:
            from services.netdisk_rapid.errors import NetdiskRapidError

            raise NetdiskRapidError("QUARK_SHARE_NO_FILE", f"{self.display_name}分享中没有可处理文件")
        return files[0]

    async def delete_temporary_resource(self, resource: TemporaryResourceRecord) -> None:
        if not resource.file_id:
            from services.netdisk_rapid.errors import NetdiskRapidError

            raise NetdiskRapidError("QUARK_TEMP_CLEANUP_INVALID", f"{self.display_name}临时目录记录无效")
        credential = await self._get_credential()
        await self.quark_client.delete_entry(resource.file_id, credential.cookie)

    async def _get_credential(self):
        return await getattr(self.credential_gateway, self.credential_method)()

    async def _poll_source(self, path: str):
        last_error: BaseException | None = None
        for attempt in range(self.poll_attempts):
            try:
                return await self.openlist_adapter.object_for_input(OpenListInput("path", path, None, None, None))
            except BaseException as exc:
                last_error = exc
                if attempt + 1 < self.poll_attempts:
                    await asyncio.sleep(self.poll_interval)
        assert last_error is not None
        raise last_error

    def _safe_owner(self, owner_id: str) -> str:
        cleaned = _SAFE_OWNER_RE.sub("-", owner_id).strip("-")[:64]
        if cleaned:
            return cleaned
        return hashlib.sha256(owner_id.encode()).hexdigest()[:24]


class QuarkSavedShareCleanupAdapter:
    def __init__(self, provider_bridges: dict[str, QuarkShareBridge], openlist_adapter: Any) -> None:
        self.provider_bridges = provider_bridges
        self.openlist_adapter = openlist_adapter

    async def delete_temporary_storage(self, resource: TemporaryResourceRecord) -> None:
        if resource.resource_type == "provider_saved_share":
            bridge = self.provider_bridges.get(resource.provider)
            if bridge is not None:
                await bridge.delete_temporary_resource(resource)
                return
        await self.openlist_adapter.delete_temporary_storage(resource)
