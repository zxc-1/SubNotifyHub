from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RangeReader, RapidShareEntry, RapidShareListing, SourceObject, TemporaryResourceRecord
from services.netdisk_rapid.provider_registry import require_dynamic_openlist_provider

_NOT_FOUND_CODES = {"OPENLIST_STORAGE_NOT_FOUND", "OPENLIST_NOT_FOUND", "SOURCE_LINK_NOT_FOUND"}


class DynamicOpenListAdapter(Protocol):
    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord: ...

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]: ...

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None: ...

    async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]: ...

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject: ...

    async def range_reader_for(self, source: SourceObject) -> RangeReader | None: ...


class DynamicOpenListCapabilityGateway(Protocol):
    async def require_temporary_storage(self, provider: str) -> object | None: ...


@dataclass(frozen=True)
class DynamicOpenListStorageLease:
    temporary: TemporaryResourceRecord
    source: SourceObject
    range_reader: RangeReader | None


@dataclass(frozen=True)
class DynamicOpenListLevelListing:
    temporary: TemporaryResourceRecord
    listing: "RapidShareListing"


def dynamic_resource_id_for(detected: DetectedShare) -> str:
    spec = require_dynamic_openlist_provider(detected.provider)
    share_id_hash = hashlib.sha256(detected.share_id.encode("utf-8")).hexdigest()[:24]
    return f"openlist-dynamic:{spec.name}:{share_id_hash}"


class DynamicOpenListStorageManager:
    def __init__(
        self,
        *,
        store,
        adapter: DynamicOpenListAdapter,
        capability_gateway: DynamicOpenListCapabilityGateway,
        ttl_seconds: int,
        owner_lease_seconds: int | None = None,
        probe_owner_lease_seconds: int | None = None,
    ) -> None:
        self.store = store
        self.adapter = adapter
        self.capability_gateway = capability_gateway
        self.ttl_seconds = max(60, _positive_int(ttl_seconds, default=60))
        lease_seconds = owner_lease_seconds if owner_lease_seconds is not None else self.ttl_seconds
        self.owner_lease_seconds = max(60, _positive_int(lease_seconds, default=self.ttl_seconds))
        # 探测（TG 选择清单浏览）用更短的 owner 租约：用户停止浏览后挂载尽快被清理服务回收，
        # 而不是按住整个 ttl（默认 1h）。真任务仍用 owner_lease_seconds。
        probe_seconds = probe_owner_lease_seconds if probe_owner_lease_seconds is not None else min(self.owner_lease_seconds, 300)
        self.probe_owner_lease_seconds = max(60, _positive_int(probe_seconds, default=300))
        self._locks: dict[str, asyncio.Lock] = {}

    async def acquire(self, detected: DetectedShare, *, owner_id: str) -> DynamicOpenListStorageLease:
        current, created = await self._ensure_storage(detected, owner_id=owner_id)
        try:
            item = await self._get_dynamic_item(current)
            source = self.adapter.source_object_from_item(_item_path(item, current), item)
            range_reader = await maybe_await(self.adapter.range_reader_for(source))
            await self._mark_initialized(current)
            return DynamicOpenListStorageLease(current, source, range_reader)
        except BaseException:
            await self._rollback_initialization(current, owner_id=owner_id, created=created)
            raise

    async def list_level(self, detected: DetectedShare, *, owner_id: str, path: str | None = None) -> DynamicOpenListLevelListing:
        """列出临时挂载内某一层的全部目录项（不递归），供 TG 选择清单/钻入。

        复用同一临时挂载（不重复 create_temporary_storage）；path 为 None 时列挂载根，
        否则列指定子路径。挂载记录带 owner 租约，探测后不提交也会被清理服务按 TTL 回收。
        """
        current, created = await self._ensure_storage(detected, owner_id=owner_id, lease_seconds=self.probe_owner_lease_seconds)
        try:
            level_path = str(path or "").strip() or current.mount_path
            sources = await maybe_await(self.adapter.list_directory(level_path))
            ordered = sorted(sources or (), key=lambda item: (item.name.casefold(), item.path))
            entries = tuple(RapidShareEntry(name=item.name, size=int(item.size), is_dir=bool(item.is_dir), ref=item.path) for item in ordered)
            await self._mark_initialized(current)
            return DynamicOpenListLevelListing(temporary=current, listing=RapidShareListing(entries=entries, total=len(entries)))
        except BaseException:
            await self._rollback_initialization(current, owner_id=owner_id, created=created)
            raise

    async def preview_directory(
        self,
        detected: DetectedShare,
        *,
        owner_id: str,
        path: str | None = None,
        max_entries: int = 5000,
    ) -> tuple[int, int, bool]:
        """只读递归展开临时挂载内某目录，返回 (文件数, 总字节数, 是否被截断)，供整传前预览确认。

        复用同一临时挂载（不重复 create），BFS 遍历子目录；遍历条目数超 max_entries 时提前
        停止并置 truncated=True，避免病态深/宽目录把预览拖垮。只 list_directory，不建任务、不真传。
        """
        current, created = await self._ensure_storage(detected, owner_id=owner_id, lease_seconds=self.probe_owner_lease_seconds)
        try:
            root = str(path or "").strip() or current.mount_path
            file_count = 0
            total_bytes = 0
            visited = 0
            truncated = False
            queue: list[str] = [root]
            while queue:
                level_path = queue.pop(0)
                sources = await maybe_await(self.adapter.list_directory(level_path))
                for item in sources or ():
                    visited += 1
                    if visited > max_entries:
                        truncated = True
                        queue.clear()
                        break
                    if item.is_dir:
                        queue.append(item.path)
                    else:
                        file_count += 1
                        total_bytes += max(0, int(item.size or 0))
            await self._mark_initialized(current)
            return file_count, total_bytes, truncated
        except BaseException:
            await self._rollback_initialization(current, owner_id=owner_id, created=created)
            raise

    async def _ensure_storage(
        self,
        detected: DetectedShare,
        *,
        owner_id: str,
        lease_seconds: int | None = None,
    ) -> tuple[TemporaryResourceRecord, bool]:
        await maybe_await(self.capability_gateway.require_temporary_storage(detected.provider))
        resource_id = dynamic_resource_id_for(detected)
        now = datetime.now(UTC)
        effective_lease = self.owner_lease_seconds if lease_seconds is None else max(60, _positive_int(lease_seconds, default=self.owner_lease_seconds))
        lease_expires_at = now + timedelta(seconds=effective_lease)
        async with self._resource_lock(resource_id):
            current = await self.store.get_temp_resource(resource_id)
            created = False
            if current is not None and current.cleanup_status == "failed":
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED",
                    "PowerList failed temporary storage cleanup requires retry",
                )
            if current is not None and current.cleanup_status == "cleaning":
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CLEANUP_IN_PROGRESS",
                    "PowerList temporary storage cleanup is in progress",
                )
            if (
                current is not None
                and current.cleanup_status == "creating"
                and current.creation_claim_expires_at is not None
                and current.creation_claim_expires_at > now
            ):
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS",
                    "PowerList temporary storage creation is in progress",
                )
            if current is not None and current.expires_at <= now and current.cleanup_status not in {"creating", "done"}:
                await self._cleanup_expired_storage(current, now)
                current = await self.store.get_temp_resource(resource_id)
            if current is None or current.cleanup_status in {"creating", "done"}:
                current = await self._reserve_and_create_storage(
                    detected,
                    resource_id=resource_id,
                    owner_id=owner_id,
                    now=now,
                    lease_expires_at=lease_expires_at,
                )
                return current, True
            # 不变量：resource.expires_at 必须始终 >= 任何已授出的 owner 租约。
            # 这样一旦 expires_at <= now，所有租约也都过期 → 必无 active owner → 重建安全。
            # 否则 resource 先于 owner 过期，下次会重建挂载并覆盖记录，而旧挂载因 owner 租约
            # 仍 active 永不被清理服务回收 → OpenList 侧孤儿泄漏（M1）。create/复用两条路径同守此不变量。
            if current.expires_at < lease_expires_at:
                current = replace(current, expires_at=lease_expires_at)
            current, _owner = await self.store.upsert_temp_resource_and_acquire(
                current,
                owner_id,
                lease_expires_at,
                current.lifecycle_version,
            )
        return current, created

    async def _reserve_and_create_storage(
        self,
        detected: DetectedShare,
        *,
        resource_id: str,
        owner_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> TemporaryResourceRecord:
        claim_token = uuid.uuid4().hex
        reservation = TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="openlist_storage",
            provider=detected.provider,
            mount_path=None,
            file_id=None,
            source_identity=f"{detected.provider}:{resource_id}",
            expires_at=now + timedelta(minutes=5),
            cleanup_status="creating",
            initialization_pending=True,
        )
        reserved = await self.store.reserve_temp_resource_creation(
            reservation,
            now,
            now + timedelta(minutes=5),
            claim_token,
        )
        if reserved is None:
            raise NetdiskRapidError(
                "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS",
                "PowerList temporary storage creation is in progress",
            )
        try:
            record, upstream = await self._create_storage_record(detected, resource_id, now)
        except BaseException:
            await self.store.abandon_temp_resource_creation(resource_id, claim_token)
            raise
        if record.expires_at < lease_expires_at:
            record = replace(record, expires_at=lease_expires_at)
        try:
            committed = await self.store.commit_temp_resource_creation(
                record,
                owner_id,
                lease_expires_at,
                claim_token,
            )
        except BaseException as exc:
            await self._compensate_uncommitted_storage(upstream, record, claim_token, exc)
            raise
        if committed is None:
            error = NetdiskRapidError(
                "OPENLIST_DYNAMIC_STORAGE_CREATE_IN_PROGRESS",
                "PowerList temporary storage creation reservation was lost",
            )
            await self._compensate_uncommitted_storage(upstream, record, claim_token, error)
            raise error
        return committed[0]

    async def _compensate_uncommitted_storage(
        self,
        upstream: TemporaryResourceRecord,
        record: TemporaryResourceRecord,
        claim_token: str,
        original_error: BaseException,
    ) -> None:
        try:
            await maybe_await(self.adapter.delete_temporary_storage(upstream))
        except BaseException as cleanup_error:
            evidence_id = f"{record.resource_id}:orphan:{hashlib.sha256(claim_token.encode()).hexdigest()[:16]}"
            evidence = replace(
                record,
                resource_id=evidence_id,
                expires_at=datetime.now(UTC),
                cleanup_status="failed",
                cleanup_attempt_count=1,
                last_error=str(cleanup_error),
                initialization_pending=False,
            )
            try:
                await self.store.upsert_temp_resource(evidence)
            except BaseException as evidence_error:
                original_error.add_note(f"compensation evidence persistence also failed: {type(evidence_error).__name__}")
        finally:
            try:
                await self.store.abandon_temp_resource_creation(record.resource_id, claim_token)
            except BaseException as abandon_error:
                original_error.add_note(f"reservation abandon failed: {type(abandon_error).__name__}")

    async def _cleanup_expired_storage(self, current: TemporaryResourceRecord, now: datetime) -> None:
        claimed = await self.store.claim_temp_resource_cleanup(
            current.resource_id,
            now,
            now + timedelta(minutes=5),
        )
        if claimed is None:
            raise NetdiskRapidError(
                "OPENLIST_DYNAMIC_STORAGE_CLEANUP_IN_PROGRESS",
                "PowerList temporary storage cleanup is in progress",
            )
        try:
            await maybe_await(self.adapter.delete_temporary_storage(claimed))
        except NetdiskRapidError as exc:
            if exc.code not in _NOT_FOUND_CODES:
                await self.store.mark_temp_cleanup_failed(current.resource_id, claimed.cleanup_claim_token, str(exc))
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED",
                    "PowerList failed temporary storage cleanup requires retry",
                ) from exc
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            await self.store.mark_temp_cleanup_failed(current.resource_id, claimed.cleanup_claim_token, str(exc))
            raise NetdiskRapidError(
                "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED",
                "PowerList failed temporary storage cleanup requires retry",
            ) from exc
        await self.store.mark_temp_cleanup_done(current.resource_id, claimed.cleanup_claim_token)

    async def _rollback_initialization(
        self,
        current: TemporaryResourceRecord,
        *,
        owner_id: str,
        created: bool,
    ) -> None:
        async with self._resource_lock(current.resource_id):
            now = datetime.now(UTC)
            claimed = await self.store.release_and_claim_temp_resource_cleanup(
                current.resource_id,
                owner_id,
                now,
                now + timedelta(minutes=5),
                current.lifecycle_version,
                require_initialization_pending=True,
            )
            if claimed is None:
                return
            try:
                await maybe_await(self.adapter.delete_temporary_storage(claimed))
            except Exception as exc:
                await self.store.mark_temp_cleanup_failed(current.resource_id, claimed.cleanup_claim_token, str(exc))
                raise NetdiskRapidError(
                    "OPENLIST_DYNAMIC_STORAGE_CLEANUP_FAILED",
                    "PowerList failed temporary storage rollback requires retry",
                ) from exc
            await self.store.mark_temp_cleanup_done(current.resource_id, claimed.cleanup_claim_token)

    async def _mark_initialized(self, current: TemporaryResourceRecord) -> None:
        async with self._resource_lock(current.resource_id):
            await self.store.mark_temp_resource_initialized(current.resource_id, current.lifecycle_version)

    def _resource_lock(self, resource_id: str) -> asyncio.Lock:
        lock = self._locks.get(resource_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[resource_id] = lock
        return lock

    async def release(self, resource_id: str, owner_id: str, lifecycle_version: int) -> None:
        await self.store.release_temp_resource_owner(resource_id, owner_id, lifecycle_version)

    async def renew(self, resource_id: str, owner_id: str, lifecycle_version: int) -> None:
        await self.store.renew_temp_resource_owner(
            resource_id,
            owner_id,
            datetime.now(UTC) + timedelta(seconds=self.owner_lease_seconds),
            lifecycle_version,
        )

    async def _create_storage_record(
        self,
        detected: DetectedShare,
        resource_id: str,
        now: datetime,
    ) -> tuple[TemporaryResourceRecord, TemporaryResourceRecord]:
        try:
            created = await maybe_await(self.adapter.create_temporary_storage(detected))
        except NetdiskRapidError:
            raise
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", str(exc)) from exc
        return (
            TemporaryResourceRecord(
                resource_id=resource_id,
                resource_type="openlist_storage",
                provider=detected.provider,
                mount_path=_path_text(created.mount_path),
                file_id=_path_text(created.resource_id),
                source_identity=f"{detected.provider}:{resource_id}",
                expires_at=now + timedelta(seconds=self.ttl_seconds),
                cleanup_status="pending",
                initialization_pending=True,
            ),
            created,
        )

    async def _get_dynamic_item(self, current: TemporaryResourceRecord) -> dict[str, object]:
        try:
            item = await maybe_await(self.adapter.get_dynamic_share_item(current))
        except NetdiskRapidError:
            raise
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", str(exc)) from exc
        if not isinstance(item, dict):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList dynamic item response is invalid")
        return item


class TempResourceCleanupService:
    def __init__(self, *, store, adapter: DynamicOpenListAdapter, batch_size: int) -> None:
        self.store = store
        self.adapter = adapter
        self.batch_size = _positive_int(batch_size, default=1)

    async def run_once(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        due = await self.store.list_due_temp_resources(now, limit=self.batch_size)
        cleaned = 0
        for resource in due:
            claimed = await self.store.claim_temp_resource_cleanup(
                resource.resource_id,
                now,
                now + timedelta(minutes=5),
            )
            if claimed is None:
                continue
            try:
                await maybe_await(self.adapter.delete_temporary_storage(claimed))
            except NetdiskRapidError as exc:
                if exc.code in _NOT_FOUND_CODES:
                    await self.store.mark_temp_cleanup_done(resource.resource_id, claimed.cleanup_claim_token)
                    cleaned += 1
                    continue
                await self.store.mark_temp_cleanup_failed(resource.resource_id, claimed.cleanup_claim_token, str(exc))
                continue
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
                await self.store.mark_temp_cleanup_failed(resource.resource_id, claimed.cleanup_claim_token, str(exc))
                continue
            await self.store.mark_temp_cleanup_done(resource.resource_id, claimed.cleanup_claim_token)
            cleaned += 1
        return cleaned


def _item_path(item: dict[str, object], current: TemporaryResourceRecord) -> str:
    return _path_text(item.get("path")) or _path_text(current.mount_path) or "/"


def _path_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _positive_int(value: object, *, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default
