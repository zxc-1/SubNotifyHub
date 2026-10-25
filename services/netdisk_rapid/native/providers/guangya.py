from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from services.netdisk_connections.native_refresh import current_native_scope
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.content import NativeTempResource

from .guangya_wire import GuangyaWireClient
from .managed import ManagedTemporaryShareProvider


class GuangyaNativeSourceProvider(ManagedTemporaryShareProvider):
    provider_id = "guangya"
    historical_provider_id = "guangya_share"
    display_name = "光鸭网盘"
    allowed_download_hosts = (".guangyapan.com", ".guangyacdn.com")
    root_endpoint = "https://api.guangyapan.com/userres/v1/get_share_access_token"
    list_endpoint = "https://api.guangyapan.com/userres/v1/get_share_page_files_list"
    resolve_endpoint = "https://api.guangyapan.com/userres/v1/get_share_page_files_list"
    download_endpoint = "https://api.guangyapan.com/userres/v1/get_res_download_url"
    source_client_class = GuangyaWireClient

    def _new_temp_resource(self, task, locator, source_identity, size):
        resource = super()._new_temp_resource(task, locator, source_identity, size)
        key = hashlib.sha256(f"{task.task_id}\0{locator.share_id}\0{locator.entry_ref}".encode()).hexdigest()[:32]
        return replace(resource, resource_id=f"native-guangya-saved:{key}")

    async def _stage_and_persist(self, task, locator, source_identity, size, source, password, credential):
        client = await self._client()
        if not isinstance(client, GuangyaWireClient):
            return await super()._stage_and_persist(task, locator, source_identity, size, source, password, credential)
        required = ("checkpoint_temp_resource", "release_temp_resource_owner", "list_temp_resources")
        if any(not callable(getattr(self.store, name, None)) for name in required):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "guangya staging checkpoint is unavailable")
        expected = self._new_temp_resource(task, locator, source_identity, size)
        record = await self.store.get_temp_resource(expected.resource_id)
        # Older checkpoints used the current size in their key. Inspect their
        # original keys before creating the stable task/share/file checkpoint.
        identity_prefix = f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}:"
        record = await self._find_staging_record(task, locator, expected, record)
        expected, record = self._resume_empty_reservation(task, expected, record, identity_prefix)
        record = await self._archive_completed_staging(record)
        if record is not None:
            self._validate_staging_record(record, task, locator, expected, identity_prefix)
            state = record.provider_state
            if state["phase"] == "copied":
                snapshot = replace(task, source_temp_resource_id=record.resource_id, source_temp_resource_version=record.lifecycle_version)
                return await self._resume_temp_resource(snapshot, locator, source_identity, size)
            renewed = await self.store.renew_temp_resource_owner(
                record.resource_id,
                task.task_id,
                datetime.now(UTC) + timedelta(minutes=5),
                record.lifecycle_version,
            )
            if renewed is None:
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staging owner is unavailable")
        else:
            record = await self._prepare_staging_record(task, locator, expected, size)

        async def checkpoint(phase, *, file_id=None, **changes):
            nonlocal record
            updated = await self.store.checkpoint_temp_resource(
                record.resource_id,
                task.task_id,
                record.lifecycle_version,
                expected_provider_state=record.provider_state,
                provider_state={**record.provider_state, **changes, "phase": phase},
                file_id=file_id,
                initialization_pending=phase != "copied",
            )
            if updated is None:
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staging owner or checkpoint changed")
            record = updated

        async def before_mutation(**changes):
            await checkpoint("copy_requested", **changes)

        try:
            staged = await client.stage_download(source=source, password=password, credential=credential, mutation_checkpoint=before_mutation)
            file_id = staged.get("file_id")
            if not isinstance(file_id, str) or not file_id or file_id in {locator.entry_ref, "0", record.provider_state.get("parent_id")}:
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staging did not produce an isolated file")
            await checkpoint("copied", file_id=file_id, copy_file_id=file_id)
        except BaseException as exc:
            try:
                await self.store.release_temp_resource_owner(record.resource_id, task.task_id, record.lifecycle_version)
            except BaseException as release_error:
                exc.add_note(f"guangya staging owner release failed: {type(release_error).__name__}")
            raise
        return NativeTempResource(record.resource_id, self._resource_kind, lifecycle_version=record.lifecycle_version, owner_id=task.task_id), file_id

    async def _prepare_staging_record(self, task, locator, expected, size):
        now = datetime.now(UTC)
        claim = uuid4().hex
        reserved = await self.store.reserve_temp_resource_creation(
            replace(expected, initialization_pending=True),
            now,
            now + timedelta(minutes=5),
            claim,
        )
        if reserved is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "guangya staging creation is in progress")
        state = {
            "version": 1,
            "phase": "prepared",
            "owner_id": task.task_id,
            "share_id": locator.share_id,
            "source_file_id": locator.entry_ref,
            "size": size,
        }
        committed = await self.store.commit_temp_resource_creation(
            replace(reserved, provider_state=state),
            task.task_id,
            now + timedelta(minutes=5),
            claim,
        )
        if committed is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staging reservation was lost")
        record = committed[0]
        return record

    def _validate_staging_record(self, record, task, locator, expected, identity_prefix):
        state = record.provider_state
        if (
            record.provider != self.provider_id
            or record.resource_type != "provider_saved_share"
            or record.account_id != task.source_account_id
            or record.credential_revision != task.source_credential_revision
            or type(state.get("version")) is not int
            or state.get("version") != 1
            or state.get("owner_id") != task.task_id
            or state.get("share_id") != locator.share_id
            or state.get("source_file_id") != locator.entry_ref
            or type(state.get("size")) is not int
            or state["size"] < 0
            or record.source_identity != f"{identity_prefix}{state['size']}"
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staging checkpoint does not match the task")
        if record.cleanup_status != "pending" or state.get("phase") not in {"prepared", "copied"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya staging result requires verification before another write")
        if record.source_identity != expected.source_identity:
            raise NetdiskRapidError("NATIVE_SOURCE_METADATA_CHANGED", "guangya source metadata changed after staging was prepared")

    async def _archive_completed_staging(self, record):
        if record is not None and record.cleanup_status == "done":
            completed_copy = (
                record.provider_state.get("phase") == "copied"
                and record.provider_state.get("guangya_recycle") == {"status": "completed", "file_id": record.file_id}
                and bool(record.file_id)
            )
            if not completed_copy and not _unwritten_checkpoint(record):
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya prior cleanup receipt requires verification")
            await self.store.upsert_temp_resource(
                replace(record, resource_id=f"{record.resource_id}:history:{record.lifecycle_version}", cleanup_status="skipped")
            )
            record = None
        return record

    def _resume_empty_reservation(self, task, expected, record, identity_prefix):
        if record is not None and record.cleanup_status == "creating" and not record.provider_state:
            if (
                record.provider != self.provider_id
                or record.resource_type != "provider_saved_share"
                or record.account_id != task.source_account_id
                or record.credential_revision != task.source_credential_revision
                or not record.source_identity.startswith(identity_prefix)
                or record.file_id is not None
                or record.creation_claim_expires_at is None
            ):
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya creation reservation does not match the task")
            if record.creation_claim_expires_at > datetime.now(UTC):
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS", "guangya staging creation is in progress")
            if record.source_identity != expected.source_identity:
                raise NetdiskRapidError("NATIVE_SOURCE_METADATA_CHANGED", "guangya source metadata changed after creation was reserved")
            expected = replace(expected, resource_id=record.resource_id)
            record = None
        return expected, record

    async def _find_staging_record(self, task, locator, expected, record):
        legacy_records = []
        identity_prefix = f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}:"
        for saved in await self.store.list_temp_resources(provider=self.provider_id):
            key = hashlib.sha256(f"{task.task_id}:{saved.source_identity}".encode()).hexdigest()[:32]
            if (
                saved.resource_id != expected.resource_id
                and saved.resource_id == f"native-guangya-saved:{key}"
                and saved.source_identity.startswith(identity_prefix)
                and saved.cleanup_status not in {"done", "skipped"}
            ):
                legacy_records.append(saved)
        if len(legacy_records) > 1 or (record is not None and legacy_records):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya has multiple staging checkpoints requiring verification")
        if legacy_records:
            record = legacy_records[0]
        return record

    async def delete_temp_resource(self, resource, credential) -> None:
        current = await self.store.get_temp_resource(resource.resource_id)
        if (
            current is None
            or current.provider != self.provider_id
            or current.resource_type != "provider_saved_share"
            or current.cleanup_status != "cleaning"
            or not current.cleanup_claim_token
            or current.cleanup_claim_token != resource.cleanup_claim_token
            or current.lifecycle_version != resource.lifecycle_version
            or current.file_id != resource.file_id
            or current.cleanup_claim_expires_at is None
            or current.cleanup_claim_expires_at <= datetime.now(UTC)
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya cleanup claim is stale")
        state = current.provider_state
        # No HTTP mutation precedes copy_requested. A terminal task's prepared
        # checkpoint may finish locally; there is no remote file to delete.
        if _unwritten_checkpoint(current):
            return
        self._validate_cleanup_file(current)
        marker = state.get("guangya_recycle")
        if marker is not None:
            if marker == {"status": "completed", "file_id": current.file_id}:
                return
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya recycle result needs verification; delete was not repeated")
        client = await self._client()
        if not callable(getattr(client, "delete_temp_resource", None)):
            raise NetdiskRapidError("NATIVE_CLEANUP_CAPABILITY_UNAVAILABLE", "guangya cleanup is unavailable")
        scope = current_native_scope(credential, provider_id=self.provider_id)
        if scope is not None:
            await scope.validate(cleanup=True)
        if isinstance(client, GuangyaWireClient) and not str((credential.values if credential else {}).get("access_token") or "").strip():
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya cleanup requires a saved access token")
        checkpoint = getattr(self.store, "checkpoint_temp_resource_cleanup", None)
        if not callable(checkpoint):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE", "guangya cleanup checkpoint is unavailable")
        requested = await checkpoint(
            current.resource_id,
            current.cleanup_claim_token,
            current.lifecycle_version,
            expected_provider_state=state,
            provider_state={**state, "guangya_recycle": {"status": "requested", "file_id": current.file_id}},
            file_id=current.file_id,
        )
        if requested is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya cleanup claim changed")
        await super().delete_temp_resource(requested, credential)
        completed = await checkpoint(
            requested.resource_id,
            requested.cleanup_claim_token,
            requested.lifecycle_version,
            expected_provider_state=requested.provider_state,
            provider_state={**requested.provider_state, "guangya_recycle": {"status": "completed", "file_id": requested.file_id}},
            file_id=requested.file_id,
        )
        if completed is None:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya recycle receipt needs verification")

    @staticmethod
    def _validate_cleanup_file(current):
        state = current.provider_state
        if not current.file_id or current.file_id == "0":
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya staging result is unknown")
        if state.get("phase") is not None and (
            state.get("phase") != "copied"
            or current.initialization_pending
            or state.get("copy_file_id") != current.file_id
            or current.file_id in {state.get("source_file_id"), state.get("parent_id"), "0"}
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "guangya staged file requires verification before cleanup")

    async def _compensate_staged_file(self, file_id, credential, resource, claim_token, original_error) -> None:
        # A lost creation receipt cannot authorize a second delete after restart.
        await self._persist_cleanup_evidence(
            resource,
            "guangya staged file requires recovery before cleanup",
            original_error,
            file_id=file_id,
            claim_token=claim_token,
            retryable=False,
        )
        try:
            await self.store.abandon_temp_resource_creation(resource.resource_id, claim_token)
        except BaseException as abandon_error:
            original_error.add_note(f"guangya reservation abandon failed: {type(abandon_error).__name__}")


def _unwritten_checkpoint(record) -> bool:
    state = record.provider_state
    return (
        record.file_id is None
        and type(state.get("version")) is int
        and state.get("version") == 1
        and state.get("phase") == "prepared"
        and all(key not in state for key in ("operation", "parent_id", "copy_file_id", "guangya_recycle"))
    )


__all__ = ["GuangyaNativeSourceProvider"]
