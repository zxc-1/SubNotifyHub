from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from httpx import HTTPError

from domain.netdisk_connections.enums import RouteMode
from services.netdisk_connections.task_secrets import TaskSecretService
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    SourceObject,
    TaskStatus,
)
from services.netdisk_rapid.native.models import SourceLocator, SourceTreeEntry, SourceTreePage
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.provider_registry import connection_provider_id
from services.netdisk_rapid.sanitization import redact_sensitive_text


class BatchTransferCoordinator:
    def __init__(
        self,
        *,
        store,
        task_service,
        openlist_adapter: Any | None = None,
        source_tree_registry: NativeProviderRegistry | None = None,
        legacy_source_tree_adapter: Any | None = None,
        task_secret_service: TaskSecretService | None = None,
        default_per_page: int = 100,
    ) -> None:
        self.store = store
        self.task_service = task_service
        self.openlist_adapter = openlist_adapter
        self.source_tree_registry = source_tree_registry or NativeProviderRegistry()
        self.legacy_source_tree_adapter = legacy_source_tree_adapter
        self.task_secret_service = task_secret_service
        self.default_per_page = _positive_int(default_per_page, default=100)

    async def start(self, batch_id: str) -> None:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        resource_id = batch.source_temp_resource_id
        try:
            if batch.status in {BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED}:
                return
            # A completed expansion is durable.  A worker retry or process
            # restart must not call the provider again or create duplicate
            # children.
            if batch.expansion_status is BatchExpansionStatus.COMPLETED:
                await self.recompute_batch_status(batch_id)
                return
            if batch.source_type == "openlist_directory" and self.openlist_adapter is None:
                raise NetdiskRapidError("OPENLIST_FROZEN", "legacy OpenList batch expansion is frozen")
            await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.RUNNING, expansion_status=BatchExpansionStatus.RUNNING))
            if batch.source_type == "provider_share_directory":
                if self._uses_legacy_tree(batch):
                    await self._expand_legacy_directory(batch_id, per_page=self.default_per_page)
                else:
                    await self._expand_native_directory(batch_id, per_page=self.default_per_page)
            else:
                await self._expand_path(batch_id, batch.source_path, recursive=batch.recursive, per_page=self.default_per_page)
            batch = await self.store.get_batch(batch_id)
            if batch is None or batch.status in {BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED}:
                return
            items = await self.store.list_batch_items(batch_id)
            await self.store.update_batch(batch_id, BatchTaskPatch(expansion_status=BatchExpansionStatus.COMPLETED, total_count=len(items)))
            if batch.source_type == "provider_share_directory" and batch.source_secret_ref:
                if self.task_secret_service is None:
                    raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
                await self.task_secret_service.delete(batch.source_secret_ref)
                await self.store.update_batch(batch_id, BatchTaskPatch(source_secret_ref=None))
            await self.recompute_batch_status(batch_id)
        except (KeyError, NetdiskRapidError, RuntimeError, TypeError, ValueError) as exc:
            await self.store.update_batch(
                batch_id,
                BatchTaskPatch(
                    expansion_status=BatchExpansionStatus.FAILED,
                    status=BatchStatus.FAILED,
                    error_code="BATCH_EXPANSION_FAILED",
                    error_message=str(exc),
                ),
            )
            raise
        finally:
            if resource_id is not None:
                await self.store.release_temp_resource_owner(
                    resource_id,
                    batch_id,
                    _legacy_lifecycle_version(batch.source_temp_resource_version),
                )

    async def _expand_native_directory(self, batch_id: str, *, per_page: int) -> None:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        provider_id = connection_provider_id(batch.provider)
        provider = self.source_tree_registry.require_source_tree_provider(provider_id)
        if not batch.source_share_id or not batch.source_entry_ref or not batch.source_entry_path:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native batch locator is incomplete")
        locator = SourceLocator(provider_id, batch.source_share_id, batch.source_entry_ref, batch.source_entry_path)
        cursor = batch.cursor
        seen_cursors: set[str] = set()
        while True:
            current = await self.store.get_batch(batch_id)
            if current is None:
                raise KeyError(batch_id)
            if current.status in {BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED}:
                return
            if cursor is not None:
                if cursor in seen_cursors:
                    raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection cursor repeated")
                seen_cursors.add(cursor)
            page = await self._native_page(provider, locator, cursor=cursor, batch=current, page_size=per_page)
            for entry in page.entries:
                if entry.is_dir:
                    # Providers are expected to return the flattened recursive
                    # selection.  A directory in this stream is not a file
                    # task and must never be treated as a successful child.
                    await self._upsert_native_item(
                        batch_id,
                        entry,
                        TaskStatus.SKIPPED,
                        task_id=None,
                        error_code="NATIVE_DIRECTORY_ENTRY_UNSUPPORTED",
                    )
                    continue
                await self._create_native_child(batch_id, entry)
            if page.next_cursor is not None:
                await self.store.update_batch(batch_id, BatchTaskPatch(cursor=page.next_cursor))
            if page.next_cursor is None:
                return
            cursor = page.next_cursor

    async def _expand_legacy_directory(self, batch_id: str, *, per_page: int) -> None:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        adapter = self.legacy_source_tree_adapter
        if adapter is None:
            raise NetdiskRapidError("NATIVE_SHARE_CONTRACT_UNAVAILABLE", "legacy source tree adapter is unavailable")
        cursor = batch.cursor
        seen_cursors: set[str] = set()
        while True:
            current = await self.store.get_batch(batch_id)
            if current is None:
                raise KeyError(batch_id)
            if current.status in {BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED}:
                return
            if cursor is not None:
                if cursor in seen_cursors:
                    raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "legacy selection cursor repeated")
                seen_cursors.add(cursor)
            page = await self._legacy_page(adapter, current, cursor=cursor, page_size=per_page)
            for entry in page.entries:
                if entry.is_dir:
                    await self._upsert_native_item(
                        batch_id,
                        entry,
                        TaskStatus.SKIPPED,
                        task_id=None,
                        error_code="NATIVE_DIRECTORY_ENTRY_UNSUPPORTED",
                    )
                    continue
                await self._create_native_child(batch_id, entry)
            if page.next_cursor is None:
                return
            await self.store.update_batch(batch_id, BatchTaskPatch(cursor=page.next_cursor))
            cursor = page.next_cursor

    async def _legacy_page(self, adapter: Any, batch: Any, *, cursor: str | None, page_size: int) -> SourceTreePage:
        secret = None
        try:
            if batch.source_secret_ref:
                if self.task_secret_service is None:
                    raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
                async with self.task_secret_service.lease(
                    secret_ref=batch.source_secret_ref,
                    owner_type="batch",
                    owner_id=batch.batch_id,
                    provider_id=connection_provider_id(batch.provider),
                ) as leased:
                    secret = leased
                    page = await adapter.expand(
                        batch,
                        cursor=cursor,
                        page_size=page_size,
                        access_secret=secret,
                    )
            else:
                page = await adapter.expand(batch, cursor=cursor, page_size=page_size, access_secret=None)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            code = exc.code if isinstance(exc, NetdiskRapidError) else "NATIVE_SOURCE_TREE_FAILED"
            password = None if secret is None else secret.password
            message = redact_sensitive_text(exc, extra_secrets=(password or "",))
            raise NetdiskRapidError(code, message) from None
        if not isinstance(page, SourceTreePage):
            raise NetdiskRapidError("NATIVE_RESPONSE_INVALID", "legacy selection page is invalid")
        return page

    @staticmethod
    def _uses_legacy_tree(batch: Any) -> bool:
        try:
            mode = batch.route_mode if isinstance(batch.route_mode, RouteMode) else RouteMode(str(batch.route_mode or ""))
        except ValueError as exc:
            raise NetdiskRapidError("ROUTE_SNAPSHOT_INVALID", "rapid route snapshot is invalid") from exc
        return mode in {RouteMode.OPENLIST_LEGACY, RouteMode.NATIVE_SHADOW}

    async def _native_page(self, provider: Any, locator: SourceLocator, *, cursor: str | None, batch, page_size: int) -> SourceTreePage:
        secret = None
        try:
            if batch.source_secret_ref:
                if self.task_secret_service is None:
                    raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
                async with self.task_secret_service.lease(
                    secret_ref=batch.source_secret_ref,
                    owner_type="batch",
                    owner_id=batch.batch_id,
                    provider_id=locator.provider_id,
                ) as leased:
                    secret = leased
                    page = await provider.expand_selection(locator, cursor=cursor, page_size=page_size, access_secret=secret)
            else:
                page = await provider.expand_selection(locator, cursor=cursor, page_size=page_size, access_secret=None)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            code = exc.code if isinstance(exc, NetdiskRapidError) else "NATIVE_SOURCE_TREE_FAILED"
            password = None if secret is None else secret.password
            message = redact_sensitive_text(exc, extra_secrets=(password or "",))
            raise NetdiskRapidError(code, message) from None
        if not isinstance(page, SourceTreePage):
            raise NetdiskRapidError("NATIVE_RESPONSE_INVALID", "native selection page is invalid")
        return page

    async def _create_native_child(self, batch_id: str, entry: SourceTreeEntry) -> None:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        existing = await self._get_existing_item(batch_id, entry.identity, batch.target_type, batch.target_cid)
        if existing is not None and existing.task_id:
            return
        receipt = await self.task_service.create_batch_child_task(
            batch_id=batch_id,
            source_identity=entry.identity,
            source_path=entry.entry_path,
            target_cid=batch.target_cid,
            target_type=batch.target_type,
            provider=batch.provider,
            source_entry_ref=entry.entry_ref,
            source_entry_path=entry.entry_path,
            source_share_id=batch.source_share_id,
        )
        await self._upsert_native_item(batch_id, entry, TaskStatus.PENDING, task_id=receipt.task_id)

    async def _upsert_native_item(
        self,
        batch_id: str,
        entry: SourceTreeEntry,
        status: TaskStatus,
        *,
        task_id: str | None,
        error_code: str | None = None,
    ) -> BatchItemRecord:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        now = datetime.now(UTC)
        return await self.store.upsert_batch_item(
            BatchItemRecord(
                batch_id=batch_id,
                source_identity=entry.identity,
                target_type=batch.target_type,
                target_cid=batch.target_cid,
                source_path=entry.entry_path,
                status=status,
                created_at=now,
                updated_at=now,
                task_id=task_id,
                size=entry.size,
                error_code=error_code,
                source_entry_ref=entry.entry_ref,
                source_entry_path=entry.entry_path,
            )
        )

    async def recompute_batch_status(self, batch_id: str):
        await self.store.recompute_batch_counters(batch_id)
        items = await self.store.list_batch_items(batch_id)
        if not items:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.FAILED))
        statuses = {item.status for item in items}
        nonterminal = {
            TaskStatus.PENDING,
            TaskStatus.DETECTING,
            TaskStatus.PROBING_NATIVE,
            TaskStatus.RECEIVING,
            TaskStatus.RESOLVING_OPENLIST,
            TaskStatus.PREFLIGHTING,
            TaskStatus.HASHING,
            TaskStatus.RAPIDING,
            TaskStatus.UPLOADING,
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.CLEANING,
        }
        if statuses & nonterminal:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.RUNNING))
        if statuses <= {TaskStatus.SUCCESS}:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.SUCCESS))
        if statuses <= {TaskStatus.CANCELLED}:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.CANCELLED))
        if TaskStatus.SUCCESS in statuses:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.PARTIAL_SUCCESS))
        if statuses <= {TaskStatus.SKIPPED}:
            return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.PARTIAL_SUCCESS))
        return await self.store.update_batch(batch_id, BatchTaskPatch(status=BatchStatus.FAILED))

    async def _expand_path(self, batch_id: str, path: str, *, recursive: bool, per_page: int) -> None:
        page_no = 1
        while True:
            batch = await self.store.get_batch(batch_id)
            if batch is None or batch.status in {BatchStatus.CANCELLED, BatchStatus.CANCEL_REQUESTED}:
                return
            page = await self._list_page(path, page_no, per_page)
            for source in page.items:
                obj = await self._source_from_page_item(path, source)
                if obj.is_dir:
                    if recursive:
                        await self._expand_path(batch_id, obj.path, recursive=recursive, per_page=per_page)
                    else:
                        await self._upsert_item(batch_id, obj, TaskStatus.SKIPPED, task_id=None, error_code="BATCH_CHILD_DIRECTORY_SKIPPED")
                    continue
                await self._create_child(batch_id, obj)
            if not page.has_more:
                return
            page_no += 1

    async def _create_child(self, batch_id: str, source: SourceObject) -> None:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        existing = await self._get_existing_item(batch_id, source.identity, batch.target_type, batch.target_cid)
        if existing is not None and existing.task_id:
            return
        receipt = await self.task_service.create_batch_child_task(
            batch_id=batch_id,
            source_identity=source.identity,
            source_path=source.path,
            target_cid=batch.target_cid,
            target_type=batch.target_type,
            provider=batch.provider,
            source_disposition=batch.source_disposition,
            source_temp_resource_id=batch.source_temp_resource_id,
            source_temp_resource_version=batch.source_temp_resource_version,
        )
        await self._upsert_item(batch_id, source, TaskStatus.PENDING, task_id=receipt.task_id)

    async def _upsert_item(
        self,
        batch_id: str,
        source: SourceObject,
        status: TaskStatus,
        *,
        task_id: str | None,
        error_code: str | None = None,
    ) -> BatchItemRecord:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        now = datetime.now(UTC)
        return await self.store.upsert_batch_item(
            BatchItemRecord(
                batch_id=batch_id,
                source_identity=source.identity,
                target_type=batch.target_type,
                target_cid=batch.target_cid,
                source_path=source.path,
                status=status,
                created_at=now,
                updated_at=now,
                task_id=task_id,
                size=source.size,
                error_code=error_code,
            )
        )

    async def _get_existing_item(self, batch_id: str, source_identity: str, target_type: str, target_cid: str) -> BatchItemRecord | None:
        for item in await self.store.list_batch_items(batch_id):
            if item.source_identity == source_identity and item.target_type == target_type and item.target_cid == target_cid:
                return item
        return None

    async def _list_page(self, path: str, page_no: int, per_page: int) -> Any:
        from services.netdisk_rapid.openlist_client import OpenListPage

        list_path = getattr(self.openlist_adapter, "list_path", None)
        if callable(list_path):
            raw = await maybe_await(list_path(path, page=page_no, per_page=per_page))
        else:
            raw = await maybe_await(self.openlist_adapter._list_path(path, page=page_no, per_page=per_page))
        if isinstance(raw, OpenListPage):
            return raw
        if raw is None or isinstance(raw, bool) or isinstance(raw, Mapping) or isinstance(raw, (str, bytes, bytearray)):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response items are invalid")
        try:
            items = tuple(raw)
        except TypeError as exc:
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response items are invalid") from exc
        return OpenListPage(items=items, page=page_no, per_page=per_page, has_more=False)

    async def _source_from_page_item(self, parent_path: str, item: object) -> SourceObject:
        if isinstance(item, SourceObject):
            return item
        if isinstance(item, dict):
            converter = getattr(self.openlist_adapter, "source_object_from_item", None)
            if callable(converter):
                raw_path = item.get("path")
                if not isinstance(raw_path, str):
                    return converter(parent_path, {**item, "path": parent_path})
                return converter(raw_path or parent_path, item)
        raise TypeError(f"unsupported OpenList directory item: {type(item)!r}")


class BatchExpansionWorker:
    def __init__(self, *, coordinator: BatchTransferCoordinator) -> None:
        self.coordinator = coordinator
        self.last_errors: dict[str, str] = {}
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._runner: asyncio.Task | None = None
        self._accepting = True

    @property
    def accepting(self) -> bool:
        return self._accepting

    async def start(self) -> None:
        if self._runner is None or self._runner.done():
            self._accepting = True
            self._runner = asyncio.create_task(self._run(), name="netdisk-rapid-batch-expansion")

    async def enqueue_batch(self, batch_id: str) -> None:
        if not self._accepting:
            raise RuntimeError("netdisk rapid batch worker is not accepting batches")
        await self.start()
        await self._queue.put(batch_id)

    async def join(self) -> None:
        await self._queue.join()

    async def stop_accepting(self) -> None:
        self._accepting = False

    async def drain_or_cancel(self, *, timeout: float = 5.0) -> None:
        self._accepting = False
        if self._runner is None:
            return
        try:
            await asyncio.wait_for(self._queue.join(), timeout=timeout)
        except asyncio.TimeoutError:
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
        if self._queue.empty():
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            batch_id = await self._queue.get()
            try:
                await self.coordinator.start(batch_id)
            except Exception as exc:
                self.last_errors[batch_id] = redact_sensitive_text(exc)
            finally:
                self._queue.task_done()


def _positive_int(value: object, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _legacy_lifecycle_version(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_NOT_OWNED", "managed resource lifecycle version is invalid")
    return value


__all__ = ["BatchTransferCoordinator", "BatchExpansionWorker"]
