from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle, TemporaryResourceRecord, TransferTaskRecord
from services.netdisk_rapid.native.content import NativeTempResource, ResolvedNativeSource
from services.netdisk_rapid.native.models import SourceLocator

from .generic import GenericNativeSourceProvider, _integer, _normalize_hash, _safe_mapping, _text


class ManagedTemporaryShareProvider(GenericNativeSourceProvider):
    """Native share adapter for providers that must stage a share file first.

    Some providers expose a share listing API but only issue stable download
    links for files copied into the authenticated user's drive.  This adapter
    makes that requirement explicit and persists the staged remote file before
    returning a source, so task retries and process restarts can resume safely.
    """

    temp_resource_kind_suffix = "saved_share"

    def __init__(
        self,
        *,
        client: Any | None = None,
        http_client: Any | None = None,
        client_factory: Any | None = None,
        credential_resolver: Any | None = None,
        store: Any | None = None,
        temp_resource_ttl_seconds: int = 3600,
    ) -> None:
        super().__init__(
            client=client,
            http_client=http_client,
            client_factory=client_factory,
            credential_resolver=credential_resolver,
        )
        self.store = store
        if not isinstance(temp_resource_ttl_seconds, int) or isinstance(temp_resource_ttl_seconds, bool):
            raise ValueError("temp_resource_ttl_seconds must be an integer")
        self.temp_resource_ttl_seconds = max(60, temp_resource_ttl_seconds)

    async def resolve(
        self,
        task: TransferTaskRecord,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ResolvedNativeSource:
        locator = self._task_locator(task)
        password = None if access_secret is None else access_secret.password
        async with self._credential_lease(
            "share_read",
            credential,
            account_id=_text(getattr(task, "source_account_id", None)) or None,
        ) as active_credential:
            raw = await self._call(
                "resolve",
                task=task,
                share_id=locator.share_id,
                entry_ref=locator.entry_ref,
                password=password,
                credential=active_credential,
            )
            if not isinstance(raw, dict) and not hasattr(raw, "get"):
                raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source response is invalid")
            raw_mapping = dict(raw)
            name = _text(raw_mapping.get("name") or raw_mapping.get("file_name") or raw_mapping.get("fileName"))
            size = _integer(raw_mapping.get("size", 0), "NATIVE_SOURCE_RESPONSE_INVALID")
            if not name:
                raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source metadata is incomplete")
            self._require_temp_store()
            source_identity = _text(raw_mapping.get("identity") or raw_mapping.get("source_identity")) or (
                f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}"
            )
            raw_mapping.setdefault("id", locator.entry_ref)
            raw_mapping.setdefault("entry_ref", locator.entry_ref)
            raw_mapping.setdefault("share_id", locator.share_id)

            has_snapshot = bool(_text(task.source_temp_resource_id)) or task.source_temp_resource_version is not None
            if has_snapshot:
                temp_resource, staged_file_id = await self._resume_temp_resource(task, locator, source_identity, size)
            else:
                temp_resource, staged_file_id = await self._stage_and_persist(task, locator, source_identity, size, raw_mapping, password, active_credential)

        staged_payload: dict[str, object] = {
            "id": staged_file_id,
            "entry_ref": staged_file_id,
            "file_id": staged_file_id,
            "share_id": locator.share_id,
        }
        return ResolvedNativeSource(
            provider_id=self.provider_id,
            identity=source_identity,
            name=name,
            size=size,
            hashes=HashBundle(
                sha1=_normalize_hash(raw_mapping.get("sha1") or raw_mapping.get("hash"), 40),
                md5=_normalize_hash(raw_mapping.get("md5"), 32),
                provider_hash={"source_entry_ref": locator.entry_ref, "staged_file_id": staged_file_id},
                provenance="native_share",
            ),
            content=None,
            temp_resource=temp_resource,
            refresh_hint=self._refresh_hint(staged_payload),
        )

    async def refresh_content(
        self,
        source: ResolvedNativeSource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ):
        # GenericNativeSourceProvider already validates the signed URL host and
        # exposes a range reader; this class only changes which file is queried.
        return await super().refresh_content(source, credential, access_secret)

    async def cleanup(
        self,
        resource: NativeTempResource | None,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> None:
        del access_secret
        if resource is None:
            return
        if await self._client() is None:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.display_name} native client is unavailable")
        if resource.kind != self._resource_kind:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource is invalid")
        self._require_temp_store()
        resource_id = _text(resource.resource_id)
        record = await self.store.get_temp_resource(resource_id)
        if record is None or record.provider != self.provider_id or record.resource_type != "provider_saved_share":
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_FOUND", "native temporary resource is unavailable")
        expected_version = resource.lifecycle_version if resource.lifecycle_version is not None else record.lifecycle_version
        if expected_version != record.lifecycle_version:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource ownership is stale")
        now = datetime.now(UTC)
        if resource.owner_id:
            claimed = await self.store.release_and_claim_temp_resource_cleanup(
                resource_id,
                resource.owner_id,
                now,
                now + timedelta(minutes=5),
                expected_version,
            )
        else:
            claimed = await self.store.claim_temp_resource_cleanup(resource_id, now, now + timedelta(minutes=5))
        if claimed is None:
            return
        if not _text(claimed.file_id):
            error = NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource file id is missing")
            await self._mark_cleanup_failed_safely(claimed, error)
            raise error
        try:
            async with self._credential_lease("source_cleanup", credential, account_id=claimed.account_id) as active_credential:
                await self.delete_temp_resource(claimed, active_credential)
        except BaseException as delete_error:
            await self._mark_cleanup_failed_safely(claimed, delete_error)
            raise
        try:
            await self.store.mark_temp_cleanup_done(resource_id, claimed.cleanup_claim_token or "")
        except BaseException as marker_error:
            marker_error.add_note("native temporary resource cleanup completion marker persistence failed")
            await self._persist_cleanup_evidence(
                claimed,
                "native temporary resource cleanup completion marker failed",
                marker_error,
                retryable=False,
            )
            raise

    async def delete_temp_resource(self, resource: TemporaryResourceRecord, credential: CredentialPayload | None) -> None:
        if (
            resource.provider != self.provider_id
            or resource.resource_type != "provider_saved_share"
            or resource.cleanup_status != "cleaning"
            or not _text(resource.file_id)
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource is invalid")
        client = await self._client()
        method = getattr(client, "delete_temp_resource", None) if client is not None else None
        if not callable(method):
            raise NetdiskRapidError("NATIVE_CLEANUP_CAPABILITY_UNAVAILABLE", "native source cleanup is unavailable")
        await self._invoke(method, file_id=str(resource.file_id), resource=resource, credential=credential)

    @property
    def _resource_kind(self) -> str:
        return f"{self.provider_id}_{self.temp_resource_kind_suffix}"

    def _refresh_hint(self, payload: dict[str, object]) -> Any:
        # Reuse the base hint type without exposing secrets in repr/state.
        from .generic import _GenericRefreshHint

        return _GenericRefreshHint(_safe_mapping(payload))

    async def _stage_and_persist(
        self,
        task: TransferTaskRecord,
        locator: SourceLocator,
        source_identity: str,
        size: int,
        source: dict[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> tuple[NativeTempResource, str]:
        resource = self._new_temp_resource(task, locator, source_identity, size)
        claim_token = hashlib.sha256(f"{resource.resource_id}:{datetime.now(UTC).timestamp()}".encode()).hexdigest()
        now = datetime.now(UTC)
        reserved = await self.store.reserve_temp_resource_creation(resource, now, now + timedelta(minutes=5), claim_token)
        if reserved is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "native temporary resource creation is in progress")
        client = await self._client()
        try:
            stage_method = getattr(client, "stage_download", None) if client is not None else None
            if not callable(stage_method):
                raise NetdiskRapidError("NATIVE_SHARE_CONTRACT_UNAVAILABLE", "native source staging is unavailable")
            staged = await self._invoke(
                stage_method,
                source=source,
                task=task,
                share_id=locator.share_id,
                entry_ref=locator.entry_ref,
                password=password,
                credential=credential,
            )
            if not hasattr(staged, "get"):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "native staging response is invalid")
            file_id = _text(staged.get("file_id") or staged.get("saved_file_id") or staged.get("id") or staged.get("entry_ref"))
            if not file_id:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "native staging response is incomplete")
        except BaseException:
            await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
            raise

        committed_record = replace(resource, file_id=file_id, cleanup_status="pending")
        try:
            committed = await self.store.commit_temp_resource_creation(
                committed_record,
                task.task_id,
                resource.expires_at,
                claim_token,
            )
        except BaseException as exc:
            await self._compensate_staged_file(file_id, credential, committed_record, claim_token, exc)
            raise
        if committed is None:
            error = NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "native temporary resource reservation was lost")
            await self._compensate_staged_file(file_id, credential, committed_record, claim_token, error)
            raise error
        committed_record = committed[0]
        return (
            NativeTempResource(
                resource.resource_id,
                self._resource_kind,
                lifecycle_version=committed_record.lifecycle_version,
                owner_id=task.task_id,
            ),
            file_id,
        )

    async def _resume_temp_resource(
        self,
        task: TransferTaskRecord,
        locator: SourceLocator,
        source_identity: str,
        size: int,
    ) -> tuple[NativeTempResource, str]:
        resource_id = _text(task.source_temp_resource_id)
        expected_version = task.source_temp_resource_version
        if not resource_id or not isinstance(expected_version, int) or isinstance(expected_version, bool) or expected_version < 1:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource snapshot is invalid")
        record = await self.store.get_temp_resource(resource_id)
        expected = self._new_temp_resource(task, locator, source_identity, size)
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
            or not _text(record.file_id)
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource snapshot is not owned")
        renewed = await self.store.renew_temp_resource_owner(
            resource_id,
            task.task_id,
            datetime.now(UTC) + timedelta(minutes=5),
            expected_version,
        )
        if renewed is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native temporary resource owner lease is unavailable")
        return (
            NativeTempResource(resource_id, self._resource_kind, lifecycle_version=record.lifecycle_version, owner_id=task.task_id),
            str(record.file_id),
        )

    def _new_temp_resource(self, task: TransferTaskRecord, locator: SourceLocator, source_identity: str, size: int) -> TemporaryResourceRecord:
        identity = f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}:{size}"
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

    async def _compensate_staged_file(
        self,
        file_id: str,
        credential: CredentialPayload | None,
        resource: TemporaryResourceRecord,
        claim_token: str,
        original_error: BaseException,
    ) -> None:
        client = await self._client()
        method = getattr(client, "delete_temp_resource", None) if client is not None else None
        cleanup_failed = False
        if callable(method):
            try:
                await self._invoke(method, file_id=file_id, resource=resource, credential=credential)
            except BaseException:
                cleanup_failed = True
        else:
            cleanup_failed = True
        if cleanup_failed:
            await self._persist_cleanup_evidence(
                resource,
                "native temporary resource compensation failed",
                original_error,
                file_id=file_id,
                claim_token=claim_token,
            )
        try:
            await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
        except BaseException as abandon_error:
            original_error.add_note(f"native temporary resource reservation abandon failed: {type(abandon_error).__name__}")

    async def _mark_cleanup_failed_safely(self, resource: TemporaryResourceRecord, original_error: BaseException) -> None:
        resource_id = resource.resource_id
        claim_token = resource.cleanup_claim_token or ""
        try:
            await self.store.mark_temp_cleanup_failed(resource_id, claim_token, "native temporary resource deletion failed")
        except BaseException as marker_error:
            original_error.add_note(f"cleanup failure marker persistence failed: {type(marker_error).__name__}")
            await self._persist_cleanup_evidence(
                resource,
                "native temporary resource cleanup failure marker failed",
                original_error,
                retryable=False,
                allow_missing_file_id=True,
            )

    async def _persist_cleanup_evidence(
        self,
        resource: TemporaryResourceRecord,
        message: str,
        original_error: BaseException,
        *,
        file_id: str | None = None,
        claim_token: str | None = None,
        retryable: bool = True,
        allow_missing_file_id: bool = False,
    ) -> None:
        evidence_file_id = _text(file_id) or _text(resource.file_id)
        if not evidence_file_id and not allow_missing_file_id:
            return
        token = claim_token or resource.cleanup_claim_token or resource.creation_claim_token or resource.resource_id
        evidence = replace(
            resource,
            resource_id=f"{resource.resource_id}:orphan:{hashlib.sha256(token.encode()).hexdigest()[:16]}",
            file_id=evidence_file_id or None,
            expires_at=datetime.now(UTC),
            # Marker failures leave the primary record retryable.  The
            # evidence row is audit-only so the same remote file is not
            # scheduled for a second cleanup attempt.
            cleanup_status="failed" if retryable else "skipped",
            cleanup_attempt_count=max(1, resource.cleanup_attempt_count + 1),
            last_error=message,
            cleanup_claim_expires_at=None,
            cleanup_claim_token=None,
            creation_claim_expires_at=None,
            creation_claim_token=None,
            initialization_pending=False,
        )
        upsert = getattr(self.store, "upsert_temp_resource", None)
        if not callable(upsert):
            original_error.add_note("native temporary resource evidence persistence failed: store capability unavailable")
            return
        try:
            await upsert(evidence)
        except BaseException as evidence_error:
            original_error.add_note(f"native temporary resource evidence persistence failed: {type(evidence_error).__name__}")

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
        )
        if self.store is None or any(not callable(getattr(self.store, name, None)) for name in required):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "native temporary resource store is unavailable")


__all__ = ["ManagedTemporaryShareProvider"]


class CheckpointedTemporaryShareProvider(ManagedTemporaryShareProvider):
    """Persist mutation intent before HTTP and resume only from verified copies."""

    direct_download_first = False

    def _require_temp_store(self):
        super()._require_temp_store()
        for name in ("checkpoint_temp_resource", "checkpoint_temp_resource_cleanup", "release_temp_resource_owner"):
            if not callable(getattr(self.store, name, None)):
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "native staging checkpoint is unavailable")

    async def resolve(self, task, credential, access_secret):
        from services.netdisk_rapid.native.content import validate_source_name

        from .generic import _GenericRefreshHint

        locator = self._task_locator(task)
        key = hashlib.sha256(f"{task.task_id}\0{locator.share_id}\0{locator.entry_ref}".encode()).hexdigest()[:32]
        resource_id = f"native-{self.provider_id}-saved:{key}"
        record = await self.store.get_temp_resource(resource_id) if self.store is not None else None
        if task.source_temp_resource_id and task.source_temp_resource_id != resource_id:
            raise saved_not_owned()
        if task.source_temp_resource_version is not None and (record is None or record.lifecycle_version != task.source_temp_resource_version):
            raise saved_not_owned()
        if record is not None and record.cleanup_status == "done" and not task.source_temp_resource_id and task.source_temp_resource_version is None:
            record = None
        password = access_secret.password if access_secret else None
        async with self._credential_lease("share_read", credential, account_id=task.source_account_id) as active:
            client = await self._client()
            if client is None:
                raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "native provider is unavailable")
            if record is None:
                raw = await self._call("resolve", task=task, share_id=locator.share_id, entry_ref=locator.entry_ref, password=password, credential=active)
                if not isinstance(raw, dict) or raw.get("is_dir"):
                    raise NetdiskRapidError("NATIVE_SOURCE_NOT_FILE", "native source must be a single file")
                name = validate_source_name(_text(raw.get("name")))
                size = _integer(raw.get("size"), "NATIVE_SOURCE_RESPONSE_INVALID")
                if self.direct_download_first:
                    direct = await self._resolve_direct_source(raw, locator, name, size, password, active)
                    if direct is not None:
                        return direct
                record = await self._prepare_saved_resource(task, locator, raw, name, size, key, resource_id, client, active)
            else:
                await self._renew_saved_resource(record, task, locator, resource_id, client, active)
            try:
                record = await self._advance_saved_copy(record, client, active, password)
            except BaseException:
                await self.store.release_temp_resource_owner(resource_id, task.task_id, record.lifecycle_version)
                raise
        state = record.provider_state
        return ResolvedNativeSource(
            provider_id=self.provider_id,
            identity=record.source_identity,
            name=state["name"],
            size=state["size"],
            hashes=HashBundle(
                sha1=state.get("sha1"),
                md5=state.get("md5"),
                provider_hash={"source_entry_ref": state["source_file_id"], "staged_file_id": record.file_id},
                provenance="native_share",
            ),
            content=None,
            temp_resource=NativeTempResource(resource_id, self._resource_kind, record.lifecycle_version, task.task_id),
            refresh_hint=_GenericRefreshHint({"resource_id": resource_id, "lifecycle_version": record.lifecycle_version}),
        )

    async def _resolve_direct_source(self, raw, locator, name, size, password, active):
        from .generic import _GenericRefreshHint

        try:
            download = await self._call("get_download_url", source=raw, password=password, credential=active)
        except NetdiskRapidError as exc:
            if exc.code != "NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE":
                raise
        else:
            if not hasattr(download, "get") or not _text(download.get("url")):
                raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native direct URL is unavailable")
            return ResolvedNativeSource(
                provider_id=self.provider_id,
                identity=f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}",
                name=name,
                size=size,
                hashes=HashBundle(sha1=_normalize_hash(raw.get("sha1"), 40), md5=_normalize_hash(raw.get("md5"), 32), provenance="native_share"),
                content=None,
                refresh_hint=_GenericRefreshHint({**_safe_mapping(raw), "url": download["url"], "headers": download.get("headers") or {}}),
            )
        return None

    async def _prepare_saved_resource(self, task, locator, raw, name, size, key, resource_id, client, active):
        import uuid

        self._require_temp_store()
        if not task.source_account_id or type(task.source_credential_revision) is not int:
            raise saved_not_owned()
        context = await client.saved_context(active)
        now = datetime.now(UTC)
        initial = TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="provider_saved_share",
            provider=self.provider_id,
            mount_path=None,
            file_id=None,
            source_identity=f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}:{size}",
            expires_at=now + timedelta(seconds=self.temp_resource_ttl_seconds),
            cleanup_status="creating",
            initialization_pending=True,
            account_id=task.source_account_id,
            credential_revision=task.source_credential_revision,
        )
        claim = uuid.uuid4().hex
        reserved = await self.store.reserve_temp_resource_creation(initial, now, now + timedelta(minutes=5), claim)
        if reserved is None:
            raise saved_recovery_required()
        state = {
            **context,
            "version": 1,
            "phase": "prepared",
            "owner_id": task.task_id,
            "share_id": locator.share_id,
            "source_file_id": locator.entry_ref,
            "name": name,
            "size": size,
            "md5": _normalize_hash(raw.get("md5"), 32),
            "sha1": _normalize_hash(raw.get("sha1"), 40),
            "provider_hash": _text(raw.get("hash")) or None,
            "ancestor_ids": list(raw.get("ancestor_ids") or []),
            "folder_name": f"SubNotifyHub-{key}-{reserved.lifecycle_version}-{uuid.uuid4().hex[:12]}",
        }
        committed = await self.store.commit_temp_resource_creation(replace(reserved, provider_state=state), task.task_id, now + timedelta(minutes=5), claim)
        if committed is None:
            raise saved_not_owned()
        record = committed[0]
        return record

    async def _renew_saved_resource(self, record, task, locator, resource_id, client, active):
        self._require_temp_store()
        state = record.provider_state
        if (
            record.provider != self.provider_id
            or record.resource_type != "provider_saved_share"
            or record.cleanup_status != "pending"
            or record.account_id != task.source_account_id
            or record.credential_revision != task.source_credential_revision
            or state.get("owner_id") != task.task_id
            or state.get("share_id") != locator.share_id
            or state.get("source_file_id") != locator.entry_ref
        ):
            raise saved_not_owned()
        context = await client.saved_context(active)
        if any(context.get(k) != state.get(k) for k in ("principal", "parent_id")):
            raise saved_not_owned()
        owner = await self.store.renew_temp_resource_owner(resource_id, task.task_id, datetime.now(UTC) + timedelta(minutes=5), record.lifecycle_version)
        if owner is None:
            raise saved_not_owned()

    async def _saved_checkpoint(self, record, phase, *, file_id=None, **changes):
        updated = await self.store.checkpoint_temp_resource(
            record.resource_id,
            record.provider_state["owner_id"],
            record.lifecycle_version,
            expected_provider_state=record.provider_state,
            provider_state={**record.provider_state, **changes, "phase": phase},
            file_id=file_id,
            initialization_pending=phase != "verified",
        )
        if updated is None:
            raise saved_not_owned()
        return updated

    async def _advance_saved_copy(self, record, client, credential, password):
        phase = record.provider_state.get("phase")
        if phase == "prepared":
            record = await self._saved_checkpoint(record, "folder_requested")
            folder_id = await client.create_saved_folder(record.provider_state, credential)
            folder_extra = {}
            if isinstance(folder_id, dict):
                folder_extra = {"folder_remote_id": folder_id.get("folder_remote_id")}
                folder_id = folder_id.get("folder_id")
            if (
                not isinstance(folder_id, str)
                or not folder_id
                or folder_id in {record.provider_state["parent_id"], record.provider_state["source_file_id"], "0"}
            ):
                raise saved_recovery_required()
            record = await self._saved_checkpoint(record, "folder_ready", folder_id=folder_id, **folder_extra)
        elif phase == "folder_requested":
            # A lost mkdir receipt cannot establish ownership from a same name.
            raise saved_recovery_required()
        if record.provider_state["phase"] == "folder_ready":
            files = await client.list_saved_files(record.provider_state, credential)
            if files:
                raise saved_recovery_required()
            record = await self._saved_checkpoint(record, "copy_requested", before_ids=[])
            receipt = await client.copy_shared_file(record.provider_state, password, credential)
            if not isinstance(receipt, dict):
                raise saved_recovery_required()
            # Persist only identifiers, never URL/token/account response bodies.
            record = await self._saved_checkpoint(record, "copy_receipt", receipt={k: receipt[k] for k in ("file_id", "file_path", "task_id") if k in receipt})
        if record.provider_state["phase"] in {"copy_requested", "copy_receipt"}:
            state = record.provider_state
            receipt = state.get("receipt") or {}
            if receipt.get("task_id"):
                await client.poll_saved_copy(state, credential)
            files = await client.list_saved_files(state, credential)
            file_id = verified_saved_file(state, files)
            record = await self._saved_checkpoint(record, "verified", file_id=file_id, copy_file_id=file_id)
        if record.provider_state["phase"] != "verified" or not record.file_id:
            raise saved_recovery_required()
        return record

    async def refresh_content(self, source, credential, access_secret):
        from .generic import _GenericRefreshHint

        if source.temp_resource is None:
            payload = {
                key: value
                for key, value in source.refresh_hint.payload.items()
                if key not in {"url", "download_url", "downloadUrl", "headers", "download_headers"}
            }
            transient = replace(source, refresh_hint=_GenericRefreshHint(payload))
            return await GenericNativeSourceProvider.refresh_content(self, transient, credential, access_secret)
        hint = source.refresh_hint.payload
        record = await self.store.get_temp_resource(_text(hint.get("resource_id")))
        if (
            record is None
            or record.lifecycle_version != hint.get("lifecycle_version")
            or record.cleanup_status != "pending"
            or record.provider_state.get("phase") != "verified"
            or not record.file_id
            or source.identity != record.source_identity
            or source.size != record.provider_state.get("size")
        ):
            raise saved_not_owned()
        async with self._credential_lease("share_read", credential, account_id=record.account_id) as active:
            client = await self._client()
            context = await client.saved_context(active)
            if context.get("principal") != record.provider_state.get("principal"):
                raise saved_not_owned()
            files = await client.list_saved_files(record.provider_state, active)
            if verified_saved_file(record.provider_state, files) != record.file_id:
                raise saved_not_owned()
            download = await client.get_saved_download_url(record.provider_state, record.file_id, active)
        transient = replace(source, temp_resource=None, refresh_hint=_GenericRefreshHint(download))
        return await GenericNativeSourceProvider.refresh_content(self, transient, credential, access_secret)

    async def delete_temp_resource(self, resource, credential):
        if resource.provider != self.provider_id or resource.resource_type != "provider_saved_share" or resource.cleanup_status != "cleaning":
            raise saved_not_owned()
        client = await self._client()
        state = resource.provider_state
        context = await client.saved_context(credential)
        if context.get("principal") != state.get("principal"):
            raise saved_not_owned()
        resource = await self._recover_cleanup_copy(resource, client, credential)
        state = resource.provider_state
        if state.get("phase") != "verified" or not resource.file_id:
            raise saved_recovery_required()
        if state.get("delete_phase") == "folder_deleted":
            return

        async def checkpoint(phase):
            nonlocal resource, state
            updated = await self.store.checkpoint_temp_resource_cleanup(
                resource.resource_id,
                resource.cleanup_claim_token,
                resource.lifecycle_version,
                expected_provider_state=state,
                provider_state={**state, "delete_phase": phase},
                file_id=resource.file_id,
            )
            if updated is None:
                raise saved_not_owned()
            resource, state = updated, updated.provider_state

        if state.get("delete_phase") in {"file_requested", "folder_requested"}:
            recovered = await self._resume_saved_delete(state, resource.file_id, client, credential)
            await checkpoint(recovered)
            if recovered == "folder_deleted":
                return
        if state.get("delete_phase") != "file_deleted":
            if verified_saved_file(state, await client.list_saved_files(state, credential)) != resource.file_id:
                raise saved_not_owned()
            await checkpoint("file_requested")
            await client.delete_saved_file(state, resource.file_id, credential)
            await checkpoint("file_deleted")
        if await client.list_saved_files(state, credential):
            raise saved_recovery_required()
        await checkpoint("folder_requested")
        await client.delete_saved_folder(state, credential)
        await checkpoint("folder_deleted")

    async def _resume_saved_delete(self, state, file_id, client, credential):
        recover = getattr(client, "recover_saved_deletion", None)
        recovered = await recover(state, file_id, credential) if callable(recover) else None
        expected = "file_deleted" if state["delete_phase"] == "file_requested" else "folder_deleted"
        if recovered != expected:
            raise saved_recovery_required()
        return recovered

    async def _recover_cleanup_copy(self, resource, client, credential):
        state = resource.provider_state
        if state.get("phase") in {"copy_requested", "copy_receipt"}:
            receipt = state.get("receipt") or {}
            if receipt.get("task_id"):
                await client.poll_saved_copy(state, credential)
            file_id = verified_saved_file(state, await client.list_saved_files(state, credential))
            updated = await self.store.checkpoint_temp_resource_cleanup(
                resource.resource_id,
                resource.cleanup_claim_token,
                resource.lifecycle_version,
                expected_provider_state=state,
                provider_state={**state, "phase": "verified", "copy_file_id": file_id},
                file_id=file_id,
            )
            if updated is None:
                raise saved_not_owned()
            resource, state = updated, updated.provider_state
        return resource


def saved_not_owned():
    return NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "native saved copy ownership is invalid")


def saved_recovery_required():
    return NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "native saved copy requires verification before another mutation")


def verified_saved_file(state, files):
    if not isinstance(files, (list, tuple)):
        raise saved_recovery_required()
    matches = []
    receipt = state.get("receipt") or {}
    for item in files:
        if not isinstance(item, dict):
            raise saved_recovery_required()
        file_id = _text(item.get("id"))
        if not file_id or file_id in {state["source_file_id"], state["parent_id"], state["folder_id"], "0"} or file_id in state.get("before_ids", []):
            continue
        if (
            item.get("parent_id") != state["folder_id"]
            or item.get("name") != state["name"]
            or type(item.get("size")) is not int
            or item["size"] != state["size"]
            or item.get("is_dir")
        ):
            continue
        if receipt.get("file_id") and file_id != receipt["file_id"]:
            continue
        if receipt.get("file_path") and item.get("path") != receipt["file_path"]:
            continue
        if any(state.get(key) and str(item.get(key) or "").upper() != str(state[key]).upper() for key in ("md5", "sha1", "provider_hash")):
            continue
        matches.append(file_id)
    if len(matches) != 1:
        raise saved_recovery_required()
    return matches[0]
