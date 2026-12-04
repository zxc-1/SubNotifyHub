from __future__ import annotations

import hashlib
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle, TemporaryResourceRecord
from services.netdisk_rapid.native.content import NativeTempResource, ResolvedNativeSource, validate_source_name
from services.netdisk_rapid.native.models import scoped_source_identity

from .aliyun_saved_wire import identifier, recovery_required, validate_principal
from .generic import _GenericRefreshHint, _integer, _normalize_hash
from .managed import ManagedTemporaryShareProvider


class AliyunSavedShareProvider(ManagedTemporaryShareProvider):
    """Persist every mutation intent, including before resolve returns to the worker."""

    def _require_temp_store(self):
        super()._require_temp_store()
        required = ("checkpoint_temp_resource", "checkpoint_temp_resource_cleanup", "release_temp_resource_owner", "upsert_temp_resource")
        if any(not callable(getattr(self.store, name, None)) for name in required):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "aliyun staging checkpoint store is unavailable")

    async def resolve(self, task, credential, access_secret):
        locator = self._task_locator(task)
        scope_root_ref = access_secret.scope_root_ref if access_secret else None
        identity = getattr(task, "source_identity", "")
        base_identity, marker, _ = identity.rpartition(":scope:")
        if marker and identity != scoped_source_identity(base_identity, scope_root_ref):
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "aliyun task has lost its verified directory scope")
        if await self._client() is None:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "aliyun native client is unavailable")
        self._require_temp_store()
        key = hashlib.sha256(f"{task.task_id}\0{locator.share_id}\0{locator.entry_ref}".encode()).hexdigest()[:32]
        resource_id = f"native-aliyun-saved:{key}"
        record = await self.store.get_temp_resource(resource_id)
        snapshot = task.source_temp_resource_id
        if snapshot and snapshot != resource_id:
            raise not_owned()
        if task.source_temp_resource_version is not None and (record is None or task.source_temp_resource_version != record.lifecycle_version):
            raise not_owned()
        self._validate_reservation(record, task)
        async with self._credential_lease("share_read", credential, account_id=task.source_account_id) as active:
            client = await self._client()
            if not active.principal_key:
                _drive, principal = await client.own_drive(active)
                active = replace(active, principal_key=principal)
            if record is not None and record.cleanup_status == "pending":
                await self._renew_saved_owner(record, task, locator, active)
            else:
                record = await self._prepare_saved_copy(task, locator, access_secret, active, client, record, resource_id, key, scope_root_ref)
            try:
                record = await self._advance_saved_copy(record, task.task_id, active, access_secret, client)
                return self._saved_source(record)
            except BaseException:
                await self.store.release_temp_resource_owner(record.resource_id, task.task_id, record.lifecycle_version)
                raise

    async def _prepare_saved_copy(self, task, locator, access_secret, active, client, record, resource_id, key, scope_root_ref):
        """Resolve the shared file and durably reserve a new staging copy before any provider mutation."""
        if record is not None and record.cleanup_status == "done":
            # Reusing the resource ID must not erase a completed copy's audit.
            await self.store.upsert_temp_resource(replace(record, resource_id=f"{resource_id}:history:{record.lifecycle_version}", cleanup_status="skipped"))
        scope = {"scope_root_ref": scope_root_ref} if scope_root_ref else {}
        raw = await self._call(
            "resolve",
            task=task,
            share_id=locator.share_id,
            entry_ref=locator.entry_ref,
            password=access_secret.password if access_secret else None,
            credential=active,
            **scope,
        )
        if not isinstance(raw, dict) or raw.get("is_dir") is True:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "aliyun source must be a single file")
        name = validate_source_name(str(raw.get("name") or ""))
        size = _integer(raw.get("size"), "NATIVE_SOURCE_RESPONSE_INVALID")
        if not task.source_account_id or not isinstance(task.source_credential_revision, int):
            raise not_owned()
        drive_id, principal = await client.own_drive(active)
        now = datetime.now(UTC)
        initial = TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="provider_saved_share",
            provider=self.provider_id,
            mount_path=None,
            file_id=None,
            source_identity=f"aliyun:{locator.share_id}:{locator.entry_ref}:{size}",
            expires_at=now + timedelta(seconds=self.temp_resource_ttl_seconds),
            cleanup_status="creating",
            initialization_pending=True,
            account_id=task.source_account_id,
            credential_revision=task.source_credential_revision,
        )
        claim = uuid.uuid4().hex
        reserved = await self.store.reserve_temp_resource_creation(initial, now, now + timedelta(minutes=5), claim)
        if reserved is None:
            raise recovery_required()
        state = {
            "version": 1,
            "phase": "prepared",
            "owner_id": task.task_id,
            "principal": principal,
            "drive_id": drive_id,
            "share_id": locator.share_id,
            "source_file_id": locator.entry_ref,
            "name": name,
            "size": size,
            "sha1": _normalize_hash(raw.get("sha1"), 40),
            "folder_name": f"SubNotifyHub-{key}-{reserved.lifecycle_version}-{uuid.uuid4().hex[:12]}",
        }
        committed = await self.store.commit_temp_resource_creation(replace(reserved, provider_state=state), task.task_id, now + timedelta(minutes=5), claim)
        if committed is None:
            raise not_owned()
        return committed[0]

    async def _renew_saved_owner(self, record, task, locator, active):
        validate_record(record, active)
        state = record.provider_state
        if (
            record.account_id != task.source_account_id
            or record.credential_revision != task.source_credential_revision
            or state["share_id"] != locator.share_id
            or state["source_file_id"] != locator.entry_ref
            or state["owner_id"] != task.task_id
        ):
            raise not_owned()
        owner = await self.store.renew_temp_resource_owner(record.resource_id, task.task_id, datetime.now(UTC) + timedelta(minutes=5), record.lifecycle_version)
        if owner is None:
            raise not_owned()

    def _validate_reservation(self, record, task):
        if record is not None and record.cleanup_status not in {"pending", "done"}:
            # No HTTP mutation is possible before the prepared commit. Only an
            # expired reservation with no operation state can be reclaimed.
            if (
                record.cleanup_status != "creating"
                or record.provider != self.provider_id
                or record.resource_type != "provider_saved_share"
                or record.account_id != task.source_account_id
                or record.credential_revision != task.source_credential_revision
                or record.file_id is not None
                or record.provider_state
                or record.creation_claim_expires_at is None
                or record.creation_claim_expires_at > datetime.now(UTC)
            ):
                raise recovery_required()

    async def _checkpoint(self, record, owner_id, phase, *, file_id=None, **changes):
        state = {**record.provider_state, **changes, "phase": phase}
        updated = await self.store.checkpoint_temp_resource(
            record.resource_id,
            owner_id,
            record.lifecycle_version,
            expected_provider_state=record.provider_state,
            provider_state=state,
            file_id=file_id,
            initialization_pending=phase != "copied",
        )
        if updated is None:
            raise not_owned()
        return updated

    async def _advance_saved_copy(self, record, owner_id, credential, secret, client):
        state = record.provider_state
        validate_principal(state, credential)
        if state["phase"] == "prepared":
            record = await self._checkpoint(record, owner_id, "folder_requested")
            folder_id = await client.create_temp_folder(record.provider_state, credential)
            record = await self._checkpoint(record, owner_id, "folder_ready", folder_id=folder_id)
        elif state["phase"] == "folder_requested":
            # A same-name folder cannot prove which mkdir produced it.
            raise recovery_required()
        if record.provider_state["phase"] == "folder_ready":
            state = record.provider_state
            await client.validate_saved_folder(state, credential)
            record = await self._checkpoint(record, owner_id, "copy_requested")
            file_id, async_id = await client.copy_shared_file(record.provider_state, secret.password if secret else None, credential)
            record = await self._checkpoint(record, owner_id, "copy_requested", file_id=file_id, copy_file_id=file_id, async_task_id=async_id)
        if record.provider_state["phase"] == "copy_requested":
            state = record.provider_state
            if state.get("async_task_id"):
                await client.poll_saved_copy(state, credential)
            file_id = record.file_id
            if file_id:
                await client.verify_saved_copy(state, file_id, credential)
            else:
                file_id = await client.find_saved_copy(state, credential)
            sha1 = state.get("sha1")
            loader = getattr(client, "get_saved_file", None)
            if not sha1 and callable(loader):
                metadata = await loader(state, file_id, credential)
                if isinstance(metadata, dict):
                    sha1 = _normalize_hash(metadata.get("content_hash") or metadata.get("sha1"), 40)
            record = await self._checkpoint(record, owner_id, "copied", file_id=file_id, copy_file_id=file_id, async_task_id=None, sha1=sha1)
        if record.provider_state["phase"] != "copied" or not record.file_id:
            raise recovery_required()
        return record

    def _saved_source(self, record):
        state = record.provider_state
        return ResolvedNativeSource(
            provider_id=self.provider_id,
            identity=record.source_identity,
            name=state["name"],
            size=state["size"],
            hashes=HashBundle(
                sha1=state.get("sha1"), provider_hash={"source_entry_ref": state["source_file_id"], "staged_file_id": record.file_id}, provenance="native_share"
            ),
            content=None,
            temp_resource=NativeTempResource(record.resource_id, self._resource_kind, record.lifecycle_version, state["owner_id"]),
            refresh_hint=_GenericRefreshHint({"resource_id": record.resource_id, "lifecycle_version": record.lifecycle_version}),
        )

    async def refresh_content(self, source, credential, access_secret):
        del access_secret
        if source.provider_id != self.provider_id or not isinstance(getattr(source, "refresh_hint", None), _GenericRefreshHint):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "aliyun saved source metadata is invalid")
        hint = source.refresh_hint.payload
        self._require_temp_store()
        record = await self.store.get_temp_resource(str(hint.get("resource_id") or ""))
        if (
            record is None
            or record.lifecycle_version != hint.get("lifecycle_version")
            or record.cleanup_status != "pending"
            or record.provider_state.get("phase") != "copied"
        ):
            raise not_owned()
        if source.identity != record.source_identity or source.size != record.provider_state.get("size"):
            raise not_owned()
        async with self._credential_lease("share_read", credential, account_id=record.account_id) as active:
            if not active.principal_key:
                client = await self._client()
                _drive, principal = await client.own_drive(active)
                active = replace(active, principal_key=principal)
            validate_record(record, active)
            client = await self._client()
            download = await client.get_saved_download_url(record.provider_state, record.file_id, active)
        return self.content_handle_class(
            url=download["url"], headers=download["headers"], size=source.size, http_client=self.http_client, allowed_hosts=set(self.allowed_download_hosts)
        )

    async def cleanup(self, resource, credential, access_secret):
        del access_secret
        if resource is None:
            return
        if await self._client() is None:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "aliyun native client is unavailable")
        self._require_temp_store()
        record = await self.store.get_temp_resource(resource.resource_id)
        if resource.kind != self._resource_kind or record is None or resource.lifecycle_version != record.lifecycle_version:
            raise not_owned()
        now = datetime.now(UTC)
        if resource.owner_id:
            claimed = await self.store.release_and_claim_temp_resource_cleanup(
                record.resource_id, resource.owner_id, now, now + timedelta(minutes=5), record.lifecycle_version
            )
        else:
            claimed = await self.store.claim_temp_resource_cleanup(record.resource_id, now, now + timedelta(minutes=5))
        if claimed is None:
            return
        try:
            async with self._credential_lease("source_cleanup", credential, account_id=record.account_id) as active:
                if not active.principal_key:
                    client = await self._client()
                    _drive, principal = await client.own_drive(active, cleanup=True)
                    active = replace(active, principal_key=principal)
                await self.delete_temp_resource(claimed, active)
        except BaseException as error:
            await self._mark_cleanup_failed_safely(claimed, error)
            raise
        try:
            claimed = await self._current_cleanup_claim(claimed)
            marked = await self.store.mark_temp_cleanup_done(record.resource_id, claimed.cleanup_claim_token)
            if marked is None:
                raise not_owned()
        except BaseException as error:
            error.add_note("aliyun temporary resource cleanup completion marker persistence failed")
            await self._persist_cleanup_evidence(
                claimed, "aliyun temporary resource cleanup completion marker failed", error, retryable=False, allow_missing_file_id=True
            )
            raise

    async def _current_cleanup_claim(self, resource):
        current = await self.store.get_temp_resource(resource.resource_id)
        if (
            current is None
            or current.cleanup_status != "cleaning"
            or not resource.cleanup_claim_token
            or current.cleanup_claim_token != resource.cleanup_claim_token
            or current.lifecycle_version != resource.lifecycle_version
            or current.cleanup_claim_expires_at is None
            or current.cleanup_claim_expires_at <= datetime.now(UTC)
        ):
            raise not_owned()
        return current

    async def delete_temp_resource(self, resource, credential):
        # Both immediate cleanup and the restart sweeper arrive with a durable
        # cleanup claim; neither is allowed to reuse the task checkpoint API.
        if resource.cleanup_status != "cleaning" or not resource.cleanup_claim_token:
            raise not_owned()
        current = await self._current_cleanup_claim(resource)
        client = await self._client()
        if credential is not None and not credential.principal_key:
            _drive, principal = await client.own_drive(credential, cleanup=True)
            credential = replace(credential, principal_key=principal)
        validate_record(current, credential)
        state = current.provider_state
        if state.get("cleanup_folder_phase") == "deleted":
            return
        if state["phase"] == "prepared":
            return
        if state["phase"] == "folder_requested":
            raise recovery_required()
        if state["phase"] == "folder_ready":
            await self._cleanup_empty_folder(current, credential, client)
            return
        file_id = current.file_id
        if state["phase"] == "copy_requested":
            current = await self._recover_cleanup_copy(current, credential, client)
            state, file_id = current.provider_state, current.file_id
        if not file_id:
            raise recovery_required()

        async def before_write():
            latest = await self._current_cleanup_claim(current)
            if latest.provider_state != state or latest.file_id != file_id:
                raise not_owned()
            validate_record(latest, credential)

        await client.trash_saved_file(state, file_id, credential, before_write=before_write)
        await self._cleanup_empty_folder(current, credential, client)

    async def _recover_cleanup_copy(self, current, credential, client):
        state, file_id = current.provider_state, current.file_id
        if state.get("async_task_id"):
            await client.poll_saved_copy(state, credential, cleanup=True)
        if file_id:
            await client.verify_saved_copy(state, file_id, credential, cleanup=True)
        else:
            file_id = await client.find_saved_copy(state, credential, cleanup=True)
        updated = await self.store.checkpoint_temp_resource_cleanup(
            current.resource_id,
            current.cleanup_claim_token,
            current.lifecycle_version,
            expected_provider_state=state,
            provider_state={**state, "phase": "copied", "copy_file_id": file_id, "async_task_id": None},
            file_id=file_id,
        )
        if updated is None:
            raise not_owned()
        state = updated.provider_state
        current = updated
        return current

    async def _cleanup_empty_folder(self, current, credential, client):
        state = current.provider_state
        exists = await client.validate_empty_saved_folder(state, credential)
        latest = await self._current_cleanup_claim(current)
        if latest.provider_state != state:
            raise not_owned()
        validate_record(latest, credential)
        if exists:
            if state.get("cleanup_folder_phase") == "requested":
                raise recovery_required()
            current = await self.store.checkpoint_temp_resource_cleanup(
                current.resource_id,
                current.cleanup_claim_token,
                current.lifecycle_version,
                expected_provider_state=state,
                provider_state={**state, "cleanup_folder_phase": "requested"},
                file_id=current.file_id,
            )
            if current is None:
                raise not_owned()
            state = current.provider_state

            async def before_write():
                latest = await self._current_cleanup_claim(current)
                if latest.provider_state != state:
                    raise not_owned()
                validate_record(latest, credential)

            await client.trash_saved_folder(state, credential, before_write=before_write)
        updated = await self.store.checkpoint_temp_resource_cleanup(
            current.resource_id,
            current.cleanup_claim_token,
            current.lifecycle_version,
            expected_provider_state=state,
            provider_state={**state, "cleanup_folder_phase": "deleted"},
            file_id=current.file_id,
        )
        if updated is None:
            raise not_owned()


def not_owned():
    return NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "aliyun temporary resource ownership is stale or invalid")


def validate_record(record, credential):
    state = record.provider_state
    if (
        record.provider != "aliyun"
        or record.resource_type != "provider_saved_share"
        or not record.account_id
        or not isinstance(state, dict)
        or state.get("version") != 1
    ):
        raise not_owned()
    validate_principal(state, credential)
    if state.get("phase") not in {"prepared", "folder_requested", "folder_ready", "copy_requested", "copied"}:
        raise not_owned()
    for name in ("drive_id", "source_file_id", "share_id", "owner_id"):
        identifier(state.get(name))
    validate_source_name(str(state.get("name") or ""))
    validate_source_name(str(state.get("folder_name") or ""))
    _integer(state.get("size"), "NATIVE_TEMP_RESOURCE_NOT_OWNED")
    if state["phase"] in {"folder_ready", "copy_requested", "copied"}:
        folder_id = identifier(state.get("folder_id"))
        if folder_id in {"root", state["source_file_id"]}:
            raise not_owned()
    if record.file_id and record.file_id in {"root", state["source_file_id"], state.get("folder_id")}:
        raise not_owned()
