from __future__ import annotations

import hashlib
import inspect
import posixpath
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    DetectedShare,
    HashBundle,
    RapidShareEntry,
    RapidShareListing,
    RapidSharePage,
    TemporaryResourceRecord,
    TransferTaskRecord,
)
from services.netdisk_rapid.native.content import NativeTempResource, ResolvedNativeSource
from services.netdisk_rapid.native.models import SelectionPreview, SourceLocator, SourceRoot, SourceTreeEntry, SourceTreePage
from services.netdisk_rapid.quark_share_client import QuarkDownloadLink, QuarkShareClient, QuarkShareEntry, QuarkShareSession
from services.netdisk_rapid.range_reader import HttpRangeReader

_ROOT_REF = "0"
_DOWNLOAD_HOST_SUFFIXES = {
    "quark": (".quark.cn",),
    "uc": (".uc.cn",),
}


@dataclass(frozen=True, slots=True)
class _RefreshHint:
    session: QuarkShareSession | None = field(repr=False)
    entry: QuarkShareEntry = field(repr=False)
    link: QuarkDownloadLink | None = field(default=None, repr=False)


class _QuarkContentHandle:
    def __init__(self, *, provider_id: str, link: QuarkDownloadLink, size: int, http_client: Any) -> None:
        host = _allowed_download_host(link.url, provider_id)
        self.size = size
        self.supports_range = True
        self._reader = HttpRangeReader(link.url, link.headers, client=http_client, allowed_hosts={host})

    async def read_range(self, offset: int, length: int) -> bytes:
        return await self._reader.read_range(offset, length)

    async def iter_bytes(self, offset: int = 0) -> AsyncIterator[bytes]:
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0 or offset > self.size:
            raise NetdiskRapidError("SOURCE_RANGE_INVALID", "native content offset is invalid")
        position = offset
        while position < self.size:
            length = min(1024 * 1024, self.size - position)
            chunk = await self.read_range(position, length)
            if not chunk:
                raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", "native content ended before expected size")
            position += len(chunk)
            yield chunk


class _QuarkUcNativeSourceProvider:
    provider_id = ""
    display_name = ""
    direct_download_first = False

    def __init__(
        self,
        *,
        http_client: Any | None = None,
        client: Any | None = None,
        cookie: str | None = None,
        credential_resolver: Any | None = None,
        store: Any | None = None,
        temp_resource_ttl_seconds: int = 3600,
    ) -> None:
        if client is None:
            if http_client is None:
                raise ValueError("http_client or client is required")
            client = QuarkShareClient(http_client, provider=self.provider_id)
        self.client = client
        self.http_client = http_client or getattr(client, "http_client", None)
        self.cookie = str(cookie or "").strip()
        self.credential_resolver = credential_resolver
        self.store = store
        if not isinstance(temp_resource_ttl_seconds, int) or isinstance(temp_resource_ttl_seconds, bool):
            raise ValueError("temp_resource_ttl_seconds must be an integer")
        self.temp_resource_ttl_seconds = max(60, temp_resource_ttl_seconds)

    async def resolve_root(self, share: DetectedShare, *, access_secret: ShareAccessSecret | None) -> SourceRoot:
        self._validate_share(share)
        async with self._cookie_lease(None) as cookie:
            session = await self.client.open_share(share.share_id, _password(access_secret), cookie)
            entries = await self.client.list_entries(session, _ROOT_REF, cookie)
        if len(entries) == 1:
            entry = entries[0]
            locator = SourceLocator(self.provider_id, share.share_id, entry.fid, _child_path("/", entry.name))
            return SourceRoot(locator, entry.is_dir)
        return SourceRoot(SourceLocator(self.provider_id, share.share_id, _ROOT_REF, "/"), True)

    async def list_share(
        self,
        share: DetectedShare,
        *,
        parent_ref: str | None,
        access_secret: ShareAccessSecret | None,
    ) -> RapidShareListing:
        self._validate_share(share)
        async with self._cookie_lease(None) as cookie:
            session = await self.client.open_share(share.share_id, _password(access_secret), cookie)
            entries = await self.client.list_entries(session, _parent_ref(parent_ref), cookie)
        ordered = sorted(entries, key=lambda item: (item.name.casefold(), item.fid))
        return RapidShareListing(
            tuple(RapidShareEntry(item.name, item.size, item.is_dir, item.fid) for item in ordered),
            len(ordered),
        )

    async def iter_share_pages(
        self,
        share: DetectedShare,
        *,
        parent_ref: str | None,
        access_secret: ShareAccessSecret | None,
    ) -> AsyncIterator[RapidSharePage]:
        self._validate_share(share)
        parent = _parent_ref(parent_ref)
        async with self._cookie_lease(None) as cookie:
            session = await self.client.open_share(share.share_id, _password(access_secret), cookie)
            page = 1
            while True:
                entries, next_page = await self.client.list_entries_page(session, parent, cookie, page=page)
                yield RapidSharePage(
                    tuple(RapidShareEntry(item.name, item.size, item.is_dir, item.fid) for item in entries),
                    str(next_page) if next_page is not None else None,
                )
                if next_page is None:
                    return
                page = next_page

    async def preview_selection(
        self,
        share: DetectedShare,
        *,
        entry_refs: tuple[str, ...] | list[str],
        recursive: bool,
        access_secret: ShareAccessSecret | None,
    ) -> SelectionPreview:
        self._validate_share(share)
        selected = _selected_refs(entry_refs)
        async with self._cookie_lease(None) as cookie:
            session = await self.client.open_share(share.share_id, _password(access_secret), cookie)
            entries = await self._selected_entries(session, selected, cookie, recursive=recursive)
        files = tuple(entry for entry in entries if not entry.is_dir)
        return SelectionPreview(len(files), sum(entry.size for entry in files))

    async def expand_selection(
        self,
        locator: SourceLocator,
        *,
        cursor: str | None,
        page_size: int,
        access_secret: ShareAccessSecret | None,
    ) -> SourceTreePage:
        self._validate_locator(locator)
        limit = _page_size(page_size)
        start = _cursor_index(cursor)
        async with self._cookie_lease(None) as cookie:
            session = await self.client.open_share(locator.share_id, _password(access_secret), cookie)
            entries = await self._expanded_entries(session, locator, cookie)
        page = entries[start : start + limit]
        next_cursor = str(start + limit) if start + limit < len(entries) else None
        return SourceTreePage(tuple(page), next_cursor)

    async def resolve(
        self,
        task: TransferTaskRecord,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ResolvedNativeSource:
        self._require_temp_store()
        locator = self._task_locator(task)
        async with self._cookie_lease(credential, account_id=task.source_account_id) as cookie:
            session = await self.client.open_share(locator.share_id, _password(access_secret), cookie)
            entry = await self._find_entry(session, locator.entry_ref, cookie)
            if entry is None:
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native source entry is unavailable")
            if entry.is_dir:
                raise NetdiskRapidError("NATIVE_SOURCE_NOT_FILE", "native source entry is a directory")
            existing = await self.store.get_temp_resource(self._new_temp_resource(task, locator, entry).resource_id)
            has_snapshot = bool(task.source_temp_resource_id) or task.source_temp_resource_version is not None
            if self.direct_download_first and not has_snapshot and (existing is None or existing.cleanup_status == "done"):
                direct = await self._direct_source(locator, entry, session, cookie)
                if direct is not None:
                    return direct
            if not cookie:
                raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} saving requires an account cookie")
            temp_resource, folder_fid = await self._ensure_temp_resource(task, locator, entry, cookie)
            staged_entry = await self._complete_save(task.task_id, temp_resource, folder_fid, session, entry, cookie)
            link = await self.client.download_entry(None, staged_entry, cookie)
        return ResolvedNativeSource(
            provider_id=self.provider_id,
            identity=f"{self.provider_id}:{locator.share_id}:{entry.fid}",
            name=entry.name,
            size=entry.size,
            hashes=HashBundle(
                sha1=_normalize_hash(entry.sha1, 40),
                md5=_normalize_hash(entry.md5, 32),
                provider_hash={"fid": entry.fid},
                provenance="native_share",
            ),
            content=None,
            temp_resource=temp_resource,
            refresh_hint=_RefreshHint(None, staged_entry, link),
        )

    async def _direct_source(self, locator, entry, session, cookie):
        try:
            link = await self.client.download_entry(session, entry, cookie)
        except NetdiskRapidError as exc:
            if exc.code not in {"QUARK_DOWNLOAD_LINK_INVALID", "QUARK_SHARE_RESPONSE_INVALID"}:
                raise
            return None
        content = _QuarkContentHandle(provider_id=self.provider_id, link=link, size=entry.size, http_client=self.http_client)
        return ResolvedNativeSource(
            self.provider_id,
            f"{self.provider_id}:{locator.share_id}:{entry.fid}",
            entry.name,
            entry.size,
            HashBundle(sha1=_normalize_hash(entry.sha1, 40), md5=_normalize_hash(entry.md5, 32), provenance="native_share"),
            content=content,
            refresh_hint=_RefreshHint(session, entry, link),
        )

    async def _ensure_temp_resource(
        self,
        task: TransferTaskRecord,
        locator: SourceLocator,
        entry: QuarkShareEntry,
        cookie: str,
    ) -> tuple[NativeTempResource, str]:
        resource = self._new_temp_resource(task, locator, entry)
        has_persisted_snapshot = bool(str(task.source_temp_resource_id or "").strip()) or task.source_temp_resource_version is not None
        if not has_persisted_snapshot:
            existing = await self.store.get_temp_resource(resource.resource_id)
            if existing is not None and existing.cleanup_status == "pending":
                task = replace(task, source_temp_resource_id=existing.resource_id, source_temp_resource_version=existing.lifecycle_version)
                has_persisted_snapshot = True
        if has_persisted_snapshot:
            return await self._resume_temp_resource(task, locator, entry)
        owner_id = task.task_id
        claim_token = hashlib.sha256(f"{resource.resource_id}:{datetime.now(UTC).timestamp()}".encode()).hexdigest()
        now = datetime.now(UTC)
        reserved = await self.store.reserve_temp_resource_creation(
            resource,
            now,
            now + timedelta(minutes=5),
            claim_token,
        )
        if reserved is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "native temporary resource creation is in progress")
        try:
            folder_fid = await self.client.create_folder(_ROOT_REF, self._folder_name(owner_id), cookie)
        except BaseException:
            await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
            raise
        if not isinstance(folder_fid, str) or not folder_fid.strip() or folder_fid in {_ROOT_REF, entry.fid, entry.parent_fid, task.target_cid}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary folder id does not identify a new isolated folder")
        committed_record = replace(
            resource,
            file_id=folder_fid,
            cleanup_status="pending",
            initialization_pending=True,
            provider_state={"save_phase": "ready", "folder_fid": folder_fid},
        )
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
            error = NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "native temporary resource reservation was lost")
            await self._compensate_uncommitted_folder(committed_record, folder_fid, cookie, claim_token, error)
            raise error
        committed_record = committed[0]
        temp_resource = NativeTempResource(
            resource.resource_id,
            f"{self.provider_id}_saved_folder",
            lifecycle_version=committed_record.lifecycle_version,
            owner_id=owner_id,
        )
        return temp_resource, folder_fid

    async def _complete_save(
        self,
        owner_id: str,
        resource: NativeTempResource,
        folder_fid: str,
        session: QuarkShareSession,
        entry: QuarkShareEntry,
        cookie: str,
    ) -> QuarkShareEntry:
        record = await self.store.get_temp_resource(resource.resource_id)
        state = dict(record.provider_state)
        if state.get("folder_fid") != folder_fid:
            raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native saved source lacks durable staging evidence")
        if state.get("save_phase") == "ready":
            record = await self._checkpoint_save(owner_id, record, {**state, "save_phase": "submitting"}, pending=True)
            task_id = await self.client.save_entry(session, entry, folder_fid, cookie)
            if not isinstance(task_id, str) or not task_id.strip():
                raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native save task receipt is unavailable")
            record = await self._checkpoint_save(owner_id, record, {**record.provider_state, "save_phase": "submitted", "save_task_id": task_id}, pending=True)
        state = dict(record.provider_state)
        if state.get("save_phase") == "submitting":
            raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native save request outcome requires recovery")
        if state.get("save_phase") == "submitted":
            save_task_id = state.get("save_task_id")
            if not isinstance(save_task_id, str) or not save_task_id.strip():
                raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native save task receipt is unavailable")
            staged_fid = await self.client.wait_save_task(save_task_id, folder_fid, cookie)
            if staged_fid in {entry.fid, folder_fid, _ROOT_REF}:
                raise NetdiskRapidError("QUARK_SAVE_TASK_INVALID", "native save task did not create a new file")
            record = await self._checkpoint_save(owner_id, record, {**state, "save_phase": "complete", "staged_fid": staged_fid}, pending=False)
        state = dict(record.provider_state)
        staged_fid = state.get("staged_fid")
        if state.get("save_phase") != "complete" or not isinstance(staged_fid, str) or not staged_fid.strip() or record.initialization_pending:
            raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native saved source is not verified")
        return replace(entry, fid=staged_fid, parent_fid=folder_fid, fid_token="")

    async def _checkpoint_save(self, owner_id: str, record: TemporaryResourceRecord, state: dict[str, object], *, pending: bool) -> TemporaryResourceRecord:
        updated = await self.store.checkpoint_temp_resource(
            record.resource_id,
            owner_id,
            record.lifecycle_version,
            expected_provider_state=record.provider_state,
            provider_state=state,
            file_id=record.file_id,
            initialization_pending=pending,
        )
        if updated is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native save checkpoint ownership was lost")
        return updated

    async def _resume_temp_resource(
        self,
        task: TransferTaskRecord,
        locator: SourceLocator,
        entry: QuarkShareEntry,
    ) -> tuple[NativeTempResource, str]:
        resource_id = str(task.source_temp_resource_id or "").strip()
        expected_version = task.source_temp_resource_version
        if not resource_id or not isinstance(expected_version, int) or isinstance(expected_version, bool) or expected_version < 1:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource snapshot is invalid")
        record = await self.store.get_temp_resource(resource_id)
        expected = self._new_temp_resource(task, locator, entry)
        if (
            record is None
            or record.resource_id != resource_id
            or record.provider != self.provider_id
            or record.resource_type != "provider_saved_share"
            or record.cleanup_status != "pending"
            or record.lifecycle_version != expected_version
            or record.source_identity != expected.source_identity
            or record.account_id != task.source_account_id
            or record.credential_revision != task.source_credential_revision
            or not str(record.file_id or "").strip()
            or record.resource_id != expected.resource_id
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource snapshot is not owned")
        now = datetime.now(UTC)
        renewed = await self.store.renew_temp_resource_owner(
            resource_id,
            task.task_id,
            now + timedelta(minutes=5),
            expected_version,
        )
        if renewed is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource owner lease is unavailable")
        return (
            NativeTempResource(
                resource_id,
                f"{self.provider_id}_saved_folder",
                lifecycle_version=record.lifecycle_version,
                owner_id=task.task_id,
            ),
            str(record.file_id),
        )

    async def refresh_content(
        self,
        source: ResolvedNativeSource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> _QuarkContentHandle:
        del access_secret
        if source.provider_id != self.provider_id or not isinstance(source.refresh_hint, _RefreshHint):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source refresh metadata is invalid")
        if self.http_client is None:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native source HTTP transport is unavailable")
        hint = source.refresh_hint
        link = hint.link
        if link is None:
            async with self._cookie_lease(credential) as cookie:
                link = await self.client.download_entry(hint.session, hint.entry, cookie)
        return _QuarkContentHandle(provider_id=self.provider_id, link=link, size=source.size, http_client=self.http_client)

    async def cleanup(
        self,
        resource: NativeTempResource | None,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> None:
        del access_secret
        if resource is None:
            return
        resource_id = str(resource.resource_id or "").strip()
        if not resource_id:
            return
        if resource.kind != f"{self.provider_id}_saved_folder":
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource is invalid")
        self._require_temp_store()
        record = await self.store.get_temp_resource(resource_id)
        if record is None or record.provider != self.provider_id or record.resource_type != "provider_saved_share":
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_FOUND", "native temporary resource is unavailable")
        if record.initialization_pending or record.provider_state.get("save_phase") not in {"ready", "complete"}:
            raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", "native pending save cannot be deleted before its outcome is verified")
        expected_version = resource.lifecycle_version if resource.lifecycle_version is not None else record.lifecycle_version
        if expected_version != record.lifecycle_version:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource ownership is stale")
        owner_id = resource.owner_id
        now = datetime.now(UTC)
        if owner_id:
            claimed = await self.store.release_and_claim_temp_resource_cleanup(
                resource_id,
                owner_id,
                now,
                now + timedelta(minutes=5),
                expected_version,
            )
        else:
            claimed = await self.store.claim_temp_resource_cleanup(resource_id, now, now + timedelta(minutes=5))
        if claimed is None:
            return
        if not claimed.file_id:
            await self.store.mark_temp_cleanup_failed(resource_id, claimed.cleanup_claim_token or "", "native temporary resource file id is missing")
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource file id is missing")
        try:
            await self.delete_temp_resource(claimed, credential)
        except BaseException:
            await self.store.mark_temp_cleanup_failed(resource_id, claimed.cleanup_claim_token or "", "native temporary resource deletion failed")
            raise
        await self.store.mark_temp_cleanup_done(resource_id, claimed.cleanup_claim_token or "")

    async def delete_temp_resource(
        self,
        resource: TemporaryResourceRecord,
        credential: CredentialPayload | None,
    ) -> None:
        if (
            resource.provider != self.provider_id
            or resource.resource_type != "provider_saved_share"
            or resource.cleanup_status != "cleaning"
            or not str(resource.file_id or "").strip()
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource is invalid")
        if resource.initialization_pending or resource.provider_state.get("save_phase") not in {"ready", "complete"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "native pending save cannot be deleted before its outcome is verified")
        if resource.provider_state.get("folder_fid") != resource.file_id or resource.file_id in {_ROOT_REF, resource.provider_state.get("staged_fid")}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native cleanup lacks owned folder evidence")
        async with self._cookie_lease(credential, account_id=resource.account_id) as cookie:
            try:
                await self.client.delete_entry(str(resource.file_id), cookie)
            except NetdiskRapidError as exc:
                if exc.code != "QUARK_SHARE_EXPIRED":
                    raise

    def _require_temp_store(self) -> None:
        required = (
            "get_temp_resource",
            "reserve_temp_resource_creation",
            "commit_temp_resource_creation",
            "abandon_temp_resource_creation",
            "release_and_claim_temp_resource_cleanup",
            "claim_temp_resource_cleanup",
            "mark_temp_cleanup_done",
            "mark_temp_cleanup_failed",
            "renew_temp_resource_owner",
            "checkpoint_temp_resource",
        )
        if any(not callable(getattr(self.store, name, None)) for name in required):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "native temporary resource store is unavailable")

    def _new_temp_resource(self, task: TransferTaskRecord, locator: SourceLocator, entry: QuarkShareEntry) -> TemporaryResourceRecord:
        identity = f"{self.provider_id}:{locator.share_id}:{entry.fid}:{entry.size}"
        resource_id = f"native-{self.provider_id}-saved:{hashlib.sha256(f'{task.task_id}:{identity}'.encode()).hexdigest()[:32]}"
        now = datetime.now(UTC)
        return TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="provider_saved_share",
            provider=self.provider_id,
            mount_path=None,
            file_id=None,
            source_identity=identity,
            expires_at=now + timedelta(seconds=self.temp_resource_ttl_seconds),
            cleanup_status="creating",
            account_id=task.source_account_id,
            credential_revision=task.source_credential_revision,
        )

    def _folder_name(self, owner_id: str) -> str:
        suffix = hashlib.sha256(str(owner_id).encode()).hexdigest()[:16]
        return f"SubNotifyHub-Native-{self.provider_id}-{suffix}"

    async def _compensate_uncommitted_folder(
        self,
        resource: TemporaryResourceRecord,
        folder_fid: str,
        cookie: str,
        claim_token: str,
        original_error: BaseException,
    ) -> None:
        try:
            await self.client.delete_entry(folder_fid, cookie)
        except BaseException as cleanup_error:
            evidence = replace(
                resource,
                resource_id=f"{resource.resource_id}:orphan:{hashlib.sha256(claim_token.encode()).hexdigest()[:16]}",
                expires_at=datetime.now(UTC),
                cleanup_status="failed",
                cleanup_attempt_count=1,
                last_error="native temporary resource compensation failed",
                file_id=folder_fid,
            )
            try:
                await self.store.upsert_temp_resource(evidence)
            except BaseException as evidence_error:
                original_error.add_note(f"native temporary resource evidence persistence failed: {type(evidence_error).__name__}")
            del cleanup_error
        finally:
            try:
                await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
            except BaseException as abandon_error:
                original_error.add_note(f"native temporary resource reservation abandon failed: {type(abandon_error).__name__}")

    async def _cleanup_persisted_resource(
        self,
        resource: NativeTempResource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
        original_error: BaseException,
    ) -> None:
        try:
            await self.cleanup(resource, credential, access_secret)
        except BaseException as cleanup_error:
            original_error.add_note(f"native temporary resource cleanup failed: {type(cleanup_error).__name__}")

    async def _expanded_entries(
        self,
        session: QuarkShareSession,
        locator: SourceLocator,
        cookie: str,
    ) -> tuple[SourceTreeEntry, ...]:
        if locator.entry_ref == _ROOT_REF:
            roots = await self.client.list_entries(session, _ROOT_REF, cookie)
            return await self._flatten(session, roots, cookie, parent_path=locator.entry_path, include_directories=False)
        selected = await self._find_entry(session, locator.entry_ref, cookie)
        if selected is None:
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection entry is unavailable")
        if not selected.is_dir:
            return (self._tree_entry(locator.share_id, selected, locator.entry_path),)
        children = await self.client.list_entries(session, selected.fid, cookie)
        return await self._flatten(session, children, cookie, parent_path=locator.entry_path, include_directories=False)

    async def _selected_entries(
        self,
        session: QuarkShareSession,
        selected: tuple[str, ...],
        cookie: str,
        *,
        recursive: bool,
    ) -> tuple[QuarkShareEntry, ...]:
        output: list[QuarkShareEntry] = []
        seen: set[str] = set()
        for entry_ref in selected:
            entry = await self._find_entry(session, entry_ref, cookie)
            if entry is None:
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection entry is unavailable")
            if entry.fid not in seen:
                output.append(entry)
                seen.add(entry.fid)
            if not entry.is_dir or not recursive:
                continue
            queue = [entry.fid]
            while queue:
                children = await self.client.list_entries(session, queue.pop(0), cookie)
                for child in sorted(children, key=lambda item: (item.name.casefold(), item.fid)):
                    if child.fid in seen:
                        continue
                    seen.add(child.fid)
                    output.append(child)
                    if child.is_dir:
                        queue.append(child.fid)
        return tuple(output)

    async def _flatten(
        self,
        session: QuarkShareSession,
        entries: tuple[QuarkShareEntry, ...],
        cookie: str,
        *,
        parent_path: str,
        include_directories: bool,
    ) -> tuple[SourceTreeEntry, ...]:
        output: list[SourceTreeEntry] = []
        queue: list[tuple[QuarkShareEntry, str]] = [
            (entry, _child_path(parent_path, entry.name)) for entry in sorted(entries, key=lambda item: (item.name.casefold(), item.fid))
        ]
        seen: set[str] = set()
        while queue:
            entry, path = queue.pop(0)
            if entry.fid in seen:
                continue
            seen.add(entry.fid)
            if include_directories or not entry.is_dir:
                output.append(self._tree_entry(session.share_id, entry, path))
            if entry.is_dir:
                children = await self.client.list_entries(session, entry.fid, cookie)
                queue.extend((child, _child_path(path, child.name)) for child in sorted(children, key=lambda item: (item.name.casefold(), item.fid)))
        return tuple(output)

    async def _find_entry(self, session: QuarkShareSession, entry_ref: str, cookie: str) -> QuarkShareEntry | None:
        queue = [_ROOT_REF]
        visited: set[str] = set()
        while queue:
            parent = queue.pop(0)
            if parent in visited:
                continue
            visited.add(parent)
            entries = await self.client.list_entries(session, parent, cookie)
            for entry in entries:
                if entry.fid == entry_ref:
                    return entry
                if entry.is_dir:
                    queue.append(entry.fid)
        return None

    def _tree_entry(self, share_id: str, entry: QuarkShareEntry, path: str) -> SourceTreeEntry:
        return SourceTreeEntry(
            provider_id=self.provider_id,
            identity=f"{self.provider_id}:{share_id}:{entry.fid}",
            entry_ref=entry.fid,
            entry_path=path,
            name=entry.name,
            size=entry.size,
            is_dir=entry.is_dir,
        )

    def _validate_share(self, share: DetectedShare) -> None:
        expected = {self.provider_id, f"{self.provider_id}_share"}
        if share.provider not in expected or not str(share.share_id or "").strip():
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native share locator is invalid")

    def _validate_locator(self, locator: SourceLocator) -> None:
        if locator.provider_id != self.provider_id:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native source provider does not match locator")

    def _task_locator(self, task: TransferTaskRecord) -> SourceLocator:
        if (
            task.source_type != "provider_share_entry"
            or task.provider not in {self.provider_id, f"{self.provider_id}_share"}
            or not task.source_share_id
            or not task.source_entry_ref
            or not task.source_entry_path
        ):
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native task locator is incomplete")
        return SourceLocator(self.provider_id, task.source_share_id, task.source_entry_ref, task.source_entry_path)

    @asynccontextmanager
    async def _cookie_lease(self, credential: CredentialPayload | None, *, account_id: str | None = None):
        direct = _credential_cookie(credential) or self.cookie
        resolver = self.credential_resolver
        get_default = getattr(resolver, "get_provider_default", None)
        lease_account = getattr(resolver, "lease", None)
        get_account = getattr(resolver, "get_account", None)
        update = getattr(resolver, "update_credential", None)
        if callable(lease_account) and callable(get_account) and callable(update):
            if not account_id and callable(get_default):
                account_id = await _await_value(get_default(self.provider_id))
            if account_id:
                async with self._account_cookie_lease(account_id, direct) as active:
                    yield active
                return
        if direct:
            yield direct
            return
        if resolver is None:
            if self.provider_id == "uc" and not account_id:
                yield ""
                return
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} source account is unavailable")
        lease = await _default_lease(resolver, self.provider_id)
        if lease is None:
            if self.provider_id == "uc" and not account_id:
                yield ""
                return
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} source account is unavailable")
        if hasattr(lease, "__aenter__"):
            async with lease as leased:
                cookie = _credential_cookie(leased)
                if not cookie:
                    raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} cookie is unavailable")
                yield cookie
            return
        cookie = _credential_cookie(lease)
        if not cookie:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} cookie is unavailable")
        yield cookie

    @asynccontextmanager
    async def _account_cookie_lease(self, account_id: str, direct: str):
        resolver = self.credential_resolver
        account = await _await_value(resolver.get_account(account_id))
        revision = getattr(account, "credential_revision", None)
        if account is None or getattr(account, "provider_id", None) != self.provider_id or type(revision) is not int:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native cookie account is unavailable")
        lease = await _await_value(resolver.lease(account_id))
        async with lease as owned:
            cookie = _credential_cookie(owned)
            current = getattr(self.client, "current_cookie", None)
            current_direct = current(direct) if direct and callable(current) else direct
            if not cookie or (direct and current_direct != cookie):
                raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native cookie does not match its account owner")
            async with self._persist_cookie_lease(owned, cookie, account_id, revision) as active:
                yield active

    @asynccontextmanager
    async def _persist_cookie_lease(self, credential: CredentialPayload, cookie: str, account_id: str, revision: int):
        original_error: BaseException | None = None
        try:
            yield cookie
        except BaseException as exc:
            original_error = exc
            raise
        finally:
            current = getattr(self.client, "current_cookie", None)
            updated = current(cookie) if callable(current) else cookie
            if updated != cookie:
                payload = CredentialPayload(
                    values={**credential.as_mapping(), "cookie": updated}, principal_key=credential.principal_key, schema_version=credential.schema_version
                )
                try:
                    await _await_value(self.credential_resolver.update_credential(account_id, revision, payload))
                except BaseException:
                    if original_error is not None:
                        original_error.add_note("native rolling cookie persistence also failed")
                    else:
                        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED", "native rolling cookie could not be persisted") from None


class QuarkNativeSourceProvider(_QuarkUcNativeSourceProvider):
    provider_id = "quark"
    display_name = "Quark"


class UcNativeSourceProvider(_QuarkUcNativeSourceProvider):
    provider_id = "uc"
    display_name = "UC"


UCNativeSourceProvider = UcNativeSourceProvider


def _password(secret: ShareAccessSecret | None) -> str | None:
    return None if secret is None else secret.password


def _parent_ref(value: str | None) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized and normalized != _ROOT_REF else _ROOT_REF


def _selected_refs(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    selected = tuple(dict.fromkeys(str(value or "").strip() for value in values if str(value or "").strip()))
    if not selected:
        raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "native source selection is empty")
    return selected


def _page_size(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection page size is invalid")
    return min(value, 500)


def _cursor_index(cursor: str | None) -> int:
    if cursor in (None, ""):
        return 0
    try:
        value = int(str(cursor))
    except (TypeError, ValueError):
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection cursor is invalid") from None
    if value < 0:
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection cursor is invalid")
    return value


def _child_path(parent: str, name: str) -> str:
    segment = str(name or "").strip()
    if not segment or segment in {".", ".."} or "/" in segment or "\\" in segment or any(ord(char) < 32 for char in segment):
        raise NetdiskRapidError("NATIVE_RESPONSE_INVALID", "native source entry name is invalid")
    return posixpath.join(parent.rstrip("/") or "/", segment)


def _normalize_hash(value: object, length: int) -> str | None:
    normalized = str(value or "").strip().upper()
    if len(normalized) != length or any(char not in "0123456789ABCDEF" for char in normalized):
        return None
    return normalized


def _credential_cookie(credential: Any | None) -> str:
    values = getattr(credential, "values", None)
    if not isinstance(values, Mapping):
        return ""
    return str(values.get("cookie") or "").strip()


async def _default_lease(resolver: Any, provider_id: str) -> Any | None:
    for name in ("lease_default", "get_default_credential", "default_credential"):
        method = getattr(resolver, name, None)
        if callable(method):
            try:
                value = method(provider_id)
            except TypeError:
                value = method(provider_id, capability="source_share")
            return await value if inspect.isawaitable(value) else value
    get_default = getattr(resolver, "get_provider_default", None)
    lease = getattr(resolver, "lease", None)
    if callable(get_default) and callable(lease):
        account_id = get_default(provider_id)
        account_id = await account_id if inspect.isawaitable(account_id) else account_id
        if account_id:
            value = lease(account_id)
            return await value if inspect.isawaitable(value) else value
    return None


async def _await_value(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def _allowed_download_host(url: str, provider_id: str) -> str:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError as exc:
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL is not allowed") from exc
    if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None or port not in (None, 443):
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL is not allowed")
    suffixes = _DOWNLOAD_HOST_SUFFIXES.get(provider_id, ())
    if not any(host.endswith(suffix) for suffix in suffixes):
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL host is not allowed")
    return host


__all__ = ["QuarkNativeSourceProvider", "UCNativeSourceProvider", "UcNativeSourceProvider"]
