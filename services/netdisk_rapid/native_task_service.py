from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Any, Literal

from httpx import HTTPError

from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.creation_guard import creation_scope
from services.netdisk_rapid.credentials import _secret_owner_key, _secret_record
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    BatchTaskRecord,
    MaterialMode,
    RapidBatchSubmitReceipt,
    RapidSubmitReceipt,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.native.content import UploadCheckpoint
from services.netdisk_rapid.native.models import scoped_source_identity
from services.netdisk_rapid.options import RapidBatchOptions, build_effective_batch_options
from services.netdisk_rapid.provider_registry import connection_provider_id, share_provider_id
from services.netdisk_rapid.sanitization import redact_sensitive_text

TargetType = Literal["115_normal", "115_open"]


class NativeTaskServiceMixin:
    async def _compensate_native_submission(self, *, owner_type, owner_id, record, secret_ref, original_error):
        try:
            getter = self.store.get_task if owner_type == "task" else self.store.get_batch
            current = await getter(owner_id)
            if current is not None:
                if record is None:
                    return
                if owner_type == "task":
                    await self.store.compare_and_update_task(
                        record,
                        TransferTaskPatch(
                            status=TaskStatus.FAILED,
                            source_secret_ref=None,
                            error_code="TASK_SUBMIT_FAILED",
                            error_message="task could not be scheduled",
                        ),
                    )
                else:
                    await self.store.compare_and_update_batch(
                        record,
                        BatchTaskPatch(
                            status=BatchStatus.FAILED,
                            expansion_status=BatchExpansionStatus.FAILED,
                            source_secret_ref=None,
                            error_code="BATCH_SUBMIT_FAILED",
                            error_message="batch could not be scheduled",
                        ),
                    )
        except NetdiskRapidError as exc:
            if exc.code not in {"TASK_RETRY_CONFLICT", "BATCH_UPDATE_CONFLICT"}:
                original_error.add_note(f"native submission compensation failed: {type(exc).__name__}")
            return
        except BaseException as exc:
            original_error.add_note(f"native submission compensation failed: {type(exc).__name__}")
            return
        if secret_ref is not None and self.task_secret_service is not None:
            try:
                await self.task_secret_service.delete(secret_ref)
            except BaseException as exc:
                original_error.add_note(f"native submission secret compensation failed: {type(exc).__name__}")

    async def _compensate_retry_state(self, record, updated, acquired, cancel_marker):
        if getattr(self, "native_only", False):
            latest = await self.store.get_task(record.task_id)
            if latest is None:
                return
            expected = updated or record
            if latest.run_no != expected.run_no or latest.source_secret_ref != expected.source_secret_ref:
                return
            if updated is None:
                if latest.status is not record.status or latest.updated_at != record.updated_at:
                    return
            elif latest.status is not TaskStatus.FAILED or latest.error_code != "TASK_RETRY_ENQUEUE_FAILED":
                return
            if acquired is not None:
                await self.store.release_retry_owner(latest, acquired[0], acquired[1])
            return
        try:
            if acquired is not None:
                await self.store.release_temp_resource_owner(acquired[0], record.task_id, acquired[1])
        finally:
            self._restore_cancel_marker(record.task_id, cancel_marker)

    async def _commit_retry_failure(self, task_id, run_no):
        current = await self.store.get_task(task_id)
        if current is None or current.run_no != run_no or current.status is not TaskStatus.PENDING:
            return False
        patch = TransferTaskPatch(status=TaskStatus.FAILED, error_code="TASK_RETRY_ENQUEUE_FAILED", error_message="task retry could not be scheduled")
        try:
            await self.store.compare_and_update_task(current, patch)
        except NetdiskRapidError as exc:
            if exc.code != "TASK_RETRY_CONFLICT":
                raise
            return False
        return True

    async def _commit_retry_patch(self, record, patch, replacement):
        if getattr(self, "native_only", False):
            if replacement is not None:
                return await self.task_secret_service.commit_replacement(replacement, task=record, patch=patch)
            return await self.store.compare_and_update_task(record, patch)
        return await self.store.update_task(record.task_id, patch)

    async def _create_legacy_batch_child(self, context: dict[str, Any]) -> RapidSubmitReceipt:
        return await self._create_task(
            source_type="openlist_path",
            provider=context["provider"],
            source_identity=context["source_identity"],
            source_path=context["source_path"],
            target_cid=context["target_cid"],
            target_type=context["target_type"],
            batch_id=context["batch_id"],
            source_disposition=context["source_disposition"],
            source_temp_resource_id=context["source_temp_resource_id"],
            source_temp_resource_version=context["source_temp_resource_version"],
        )

    async def submit_native_entry(
        self,
        *,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        requested_source_account_id: str | None = None,
        requested_target_account_id: str | None = None,
        scope_root_ref: str | None = None,
    ) -> RapidSubmitReceipt:
        return await self._create_native_task(
            provider_id=provider_id,
            source_share_id=source_share_id,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            password=password,
            target_cid=target_cid,
            target_type=target_type,
            requested_source_account_id=requested_source_account_id,
            requested_target_account_id=requested_target_account_id,
            scope_root_ref=scope_root_ref,
        )

    @creation_scope(require_legacy=False)
    async def submit_native_entry_idempotent(
        self,
        *,
        request_key: str,
        payload_digest: str,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        requested_source_account_id: str | None = None,
        requested_target_account_id: str | None = None,
        allow_ordinary_upload: bool | None = None,
        target_credential_fingerprint: str | None = None,
        scope_root_ref: str | None = None,
    ) -> RapidSubmitReceipt:
        self._require_native_target(target_type)
        if not isinstance(payload_digest, str) or not payload_digest.strip() or len(payload_digest) > 256:
            raise NetdiskRapidError("VALIDATION_ERROR", "invalid Rapid submission payload digest")
        if allow_ordinary_upload is not None and type(allow_ordinary_upload) is not bool:
            raise NetdiskRapidError("VALIDATION_ERROR", "invalid Rapid task upload policy")
        if target_credential_fingerprint is not None and (
            not isinstance(target_credential_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", target_credential_fingerprint)
        ):
            raise NetdiskRapidError("VALIDATION_ERROR", "invalid Rapid target credential fingerprint")
        digest = hashlib.sha256(json.dumps([payload_digest, allow_ordinary_upload, *([scope_root_ref] if scope_root_ref else [])]).encode()).hexdigest()
        proposed = f"netdisk-rapid-{uuid.uuid4().hex}"
        reservation = await self.store.reserve_submission(request_key, digest, proposed)
        task_id = reservation["task_id"]
        if reservation["state"] == "ready":
            return RapidSubmitReceipt(task_id, "task", "pending", datetime.fromisoformat(reservation["accepted_at"]))
        route = await self._snapshot_route(task_id, provider_id, requested_source_account_id, requested_target_account_id)
        if target_credential_fingerprint is not None:
            selected_account = getattr(route, "target_account_id", None)
            if selected_account is None or not compare_digest(target_credential_fingerprint, await self.target_credential_fingerprint(selected_account)):
                raise NetdiskRapidError("ACCOUNT_IDENTITY_CHANGED", "Rapid target credentials do not match the media binding")
        secret_ref, secret_records = await self._prepare_submission_secret(task_id, provider_id, password, scope_root_ref=scope_root_ref)
        task = self._native_task_record(
            task_id,
            provider_id,
            source_share_id,
            source_entry_ref,
            source_entry_path,
            password,
            target_cid,
            target_type,
            route,
            secret_ref,
            allow_ordinary_upload,
            scope_root_ref=scope_root_ref,
        )
        task = replace(task, target_credential_fingerprint=target_credential_fingerprint)
        self._require_record_creation_allowed(task)
        snapshot = {
            "source_account_id": task.source_account_id,
            "target_account_id": task.target_account_id,
            "route_mode": getattr(task.route_mode, "value", task.route_mode),
            "route_revision": task.route_revision,
            "source_credential_revision": task.source_credential_revision,
            "target_credential_revision": task.target_credential_revision,
        }
        result = await self.store.finalize_submission(request_key, task, secret_records, snapshot)
        if result["created"]:
            try:
                await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=task.run_no))
                await self._enqueue(task_id)
            except BaseException as original_error:
                await self._compensate_native_submission(
                    owner_type="task",
                    owner_id=task_id,
                    record=task,
                    secret_ref=secret_ref,
                    original_error=original_error,
                )
                raise
        return RapidSubmitReceipt(task_id, "task", "pending", datetime.fromisoformat(result["accepted_at"]))

    async def _prepare_submission_secret(
        self, task_id: str, provider_id: str, password: str | None, *, scope_root_ref: str | None = None
    ) -> tuple[str | None, dict]:
        normalized = str(password or "").strip()
        if not normalized and scope_root_ref is None:
            return None, {}
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        replacement = await self.task_secret_service.prepare_replacement_for_task(
            task_id=task_id,
            provider_id=provider_id,
            secret=ShareAccessSecret(password=normalized or None, scope_root_ref=scope_root_ref),
            expires_at=_task_secret_expiry(),
        )
        record = replacement.record
        return record.secret_ref, {
            ("task_secret", record.secret_ref): _secret_record(record),
            ("task_secret_owner", _secret_owner_key(record)): {"secret_ref": record.secret_ref},
        }

    async def cancel_submission_by_key(self, request_key: str) -> dict:
        return await self.store.cancel_submission_by_key(request_key)

    async def target_credential_fingerprint(self, account_id: str) -> str:
        reader = getattr(getattr(self, "native_executor", None), "target_credential_fingerprint", None)
        if reader is None:
            raise NetdiskRapidError("TARGET_AUTH_MISSING", "Rapid target credential identity cannot be verified")
        return await reader(account_id)

    async def get_submission_by_key(self, request_key: str) -> dict | None:
        reservation = await self.store.get_submission_by_key(request_key)
        if reservation is None or reservation["state"] != "ready":
            return reservation
        record = await self.store.get_task(reservation["task_id"])
        if record is None:
            return {**reservation, "task_status": "deleted", "error_code": "TASK_NOT_FOUND", "target": None}
        checkpoint = UploadCheckpoint.from_json(record.upload_checkpoint_json)
        target = None
        if checkpoint and checkpoint.target_file_id:
            target = {
                "file_id": checkpoint.target_file_id,
                "parent_id": checkpoint.target_cid,
                "size": checkpoint.receipt_size,
                "sha1": checkpoint.receipt_sha1,
                "reused": checkpoint.receipt_reused,
            }
        return {
            **reservation,
            "task_status": record.status.value,
            "error_code": record.error_code,
            "target": target,
            "target_parent_id": record.target_cid,
        }

    async def submit_native_directory(
        self,
        *,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        options: RapidBatchOptions,
        requested_source_account_id: str | None = None,
        requested_target_account_id: str | None = None,
        scope_root_ref: str | None = None,
    ) -> RapidBatchSubmitReceipt:
        return await self._create_native_batch(
            provider_id=provider_id,
            source_share_id=source_share_id,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            password=password,
            target_cid=target_cid,
            target_type=target_type,
            options=options,
            requested_source_account_id=requested_source_account_id,
            requested_target_account_id=requested_target_account_id,
            scope_root_ref=scope_root_ref,
        )

    async def submit_share(
        self,
        *,
        raw_url: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
    ) -> RapidSubmitReceipt:
        if getattr(self, "native_only", False) and target_type != "115_normal":
            raise NetdiskRapidError("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target")
        if self.detector is not None:
            try:
                detected = self.detector.detect(
                    __import__("services.netdisk_rapid.models", fromlist=["ShareInput"]).ShareInput(
                        raw_url=raw_url,
                        password=password,
                    )
                )
            except NetdiskRapidError as exc:
                if exc.code != "SOURCE_UNSUPPORTED_PROVIDER":
                    raise
                # Preserve the historical enqueue-then-fail contract for
                # providers intentionally removed from the Rapid source list.
                return await self._create_task(
                    source_type="share_url",
                    provider="unknown",
                    source_identity=self._legacy_share_identity(raw_url),
                    source_path=raw_url,
                    target_cid=target_cid,
                    target_type=target_type,
                    source_password=None,
                )
            stable_provider = connection_provider_id(detected.provider)
            native = self.source_tree_registry.get(stable_provider)
            if native is not None:
                if self.task_secret_service is None:
                    raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
                safe_share = __import__("dataclasses", fromlist=["replace"]).replace(detected, password=None)
                secret = ShareAccessSecret(password=detected.password)
                root = await native.resolve_root(safe_share, access_secret=secret if secret.password is not None else None)
                if root.is_dir:
                    return await self.submit_native_directory(
                        provider_id=stable_provider,
                        source_share_id=detected.share_id,
                        source_entry_ref=root.locator.entry_ref,
                        source_entry_path=root.locator.entry_path,
                        password=detected.password,
                        target_cid=target_cid,
                        target_type=target_type,
                        options=RapidBatchOptions(recursive=True),
                        scope_root_ref=detected.root_entry_ref,
                    )
                return await self.submit_native_entry(
                    provider_id=stable_provider,
                    source_share_id=detected.share_id,
                    source_entry_ref=root.locator.entry_ref,
                    source_entry_path=root.locator.entry_path,
                    password=detected.password,
                    target_cid=target_cid,
                    target_type=target_type,
                )
            if detected.root_entry_ref is not None:
                raise NetdiskRapidError("SHARE_READONLY_LISTING_UNAVAILABLE", "native scoped share listing is unavailable")
        return await self._create_task(
            source_type="share_url",
            provider="unknown",
            source_identity=self._legacy_share_identity(raw_url),
            source_path=raw_url,
            target_cid=target_cid,
            target_type=target_type,
            source_password=password,
        )

    @creation_scope(require_legacy=False)
    async def _create_native_multi_target_batch(
        self,
        *,
        provider: str,
        source_identity: str,
        source_path: str,
        source_share_id: str | None,
        source_entry_ref: str | None,
        source_entry_path: str,
        source_password: str | None,
        targets: list[tuple[TargetType, str]],
        requested_source_account_id: str | None,
        requested_target_account_id: str | None,
    ) -> RapidBatchSubmitReceipt:
        provider_id = connection_provider_id(provider)
        if not source_share_id or not source_entry_ref or not source_entry_path:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native multi-target locator is incomplete")
        batch_id = f"netdisk-rapid-batch-{uuid.uuid4().hex}"
        route = await self._snapshot_route(batch_id, provider_id, requested_source_account_id, requested_target_account_id)
        batch_secret_ref = await self._put_task_secret(batch_id, provider_id, source_password, owner_type="batch")
        accepted_at = _now()
        effective = build_effective_batch_options(self.global_options, None)
        batch = BatchTaskRecord(
            batch_id=batch_id,
            status=BatchStatus.PENDING,
            expansion_status=BatchExpansionStatus.COMPLETED,
            target_type=targets[0][0],
            target_cid=targets[0][1],
            source_path=source_entry_path,
            created_at=accepted_at,
            updated_at=accepted_at,
            provider=share_provider_id(provider_id),
            source_type="provider_share_directory",
            source_share_id=source_share_id,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            source_secret_ref=batch_secret_ref,
            source_account_id=getattr(route, "source_account_id", None),
            target_account_id=getattr(route, "target_account_id", None),
            route_mode=getattr(route, "route_mode", None),
            route_revision=getattr(route, "route_revision", None),
            source_credential_revision=getattr(route, "source_credential_revision", None),
            target_credential_revision=getattr(route, "target_credential_revision", None),
            total_count=len(targets),
            discovered_count=len(targets),
            recursive=False,
            concurrency=min(len(targets), effective.concurrency),
        )
        created_task_ids: list[str] = []
        failed_children = 0
        try:
            await self.store.create_batch(batch)
            for target_type, target_cid in targets:
                item_identity = f"{source_identity}:{target_type}:{target_cid}"
                try:
                    receipt = await self.create_batch_child_task(
                        batch_id=batch_id,
                        source_identity=source_identity,
                        source_path=source_entry_path,
                        target_cid=target_cid,
                        target_type=target_type,
                        provider=batch.provider,
                        source_share_id=source_share_id,
                        source_entry_ref=source_entry_ref,
                        source_entry_path=source_entry_path,
                    )
                    created_task_ids.append(receipt.task_id)
                    item = BatchItemRecord(
                        batch_id=batch_id,
                        source_identity=item_identity,
                        target_type=target_type,
                        target_cid=target_cid,
                        source_path=source_entry_path,
                        status=TaskStatus.PENDING,
                        created_at=accepted_at,
                        updated_at=accepted_at,
                        task_id=receipt.task_id,
                        source_entry_ref=source_entry_ref,
                        source_entry_path=source_entry_path,
                    )
                except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                    failed_children += 1
                    item = BatchItemRecord(
                        batch_id=batch_id,
                        source_identity=item_identity,
                        target_type=target_type,
                        target_cid=target_cid,
                        source_path=source_entry_path,
                        status=TaskStatus.FAILED,
                        created_at=accepted_at,
                        updated_at=accepted_at,
                        error_code="NATIVE_CHILD_SUBMIT_FAILED",
                        error_message=redact_sensitive_text(exc, extra_secrets=(source_password or "",)),
                        source_entry_ref=source_entry_ref,
                        source_entry_path=source_entry_path,
                    )
                await self.store.upsert_batch_item(item)
            batch_error_code = None
            if failed_children:
                batch_error_code = "NATIVE_MULTI_TARGET_PARTIAL" if created_task_ids else "NATIVE_MULTI_TARGET_SUBMIT_FAILED"
            await self.store.update_batch(
                batch_id,
                BatchTaskPatch(
                    error_code=batch_error_code,
                    error_message=("one or more native target tasks could not be created" if failed_children else None),
                ),
            )
            await self.store.recompute_batch_status(batch_id)
            if batch_secret_ref is not None and self.task_secret_service is not None:
                await self.task_secret_service.delete(batch_secret_ref)
                await self.store.update_batch(batch_id, BatchTaskPatch(source_secret_ref=None))
        except BaseException as original_error:
            if batch_secret_ref is not None and self.task_secret_service is not None:
                try:
                    await self.task_secret_service.delete(batch_secret_ref)
                except BaseException as compensation_error:
                    original_error.add_note(f"native multi-target secret compensation failed: {type(compensation_error).__name__}")
            try:
                await self.store.update_batch(
                    batch_id,
                    BatchTaskPatch(
                        status=BatchStatus.FAILED,
                        source_secret_ref=None,
                        error_code="NATIVE_MULTI_TARGET_SUBMIT_FAILED",
                        error_message=redact_sensitive_text(original_error, extra_secrets=(source_password or "",)),
                    ),
                )
            except BaseException as compensation_error:
                original_error.add_note(f"native multi-target batch compensation failed: {type(compensation_error).__name__}")
            raise
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", len(targets), len(targets), accepted_at)

    @creation_scope(require_legacy=False)
    async def _create_native_task(
        self,
        *,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        requested_source_account_id: str | None,
        requested_target_account_id: str | None,
        scope_root_ref: str | None = None,
    ) -> RapidSubmitReceipt:
        self._require_native_target(target_type)
        task_id = f"netdisk-rapid-{uuid.uuid4().hex}"
        route = await self._snapshot_route(task_id, provider_id, requested_source_account_id, requested_target_account_id)
        secret_ref = await self._put_task_secret(task_id, provider_id, password, scope_root_ref=scope_root_ref)
        record = None
        try:
            accepted_at = _now()
            record = self._native_task_record(
                task_id,
                provider_id,
                source_share_id,
                source_entry_ref,
                source_entry_path,
                password,
                target_cid,
                target_type,
                route,
                secret_ref,
                accepted_at=accepted_at,
                scope_root_ref=scope_root_ref,
            )
            record = await self.store.create_task(record)
            await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=record.run_no))
            await self._enqueue(task_id)
        except BaseException as original_error:
            await self._compensate_native_submission(owner_type="task", owner_id=task_id, record=record, secret_ref=secret_ref, original_error=original_error)
            raise
        return RapidSubmitReceipt(task_id, "task", "pending", accepted_at)

    def _native_task_record(
        self,
        task_id: str,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        route,
        secret_ref: str | None,
        allow_ordinary_upload: bool | None = None,
        *,
        accepted_at: datetime | None = None,
        scope_root_ref: str | None = None,
    ) -> TransferTaskRecord:
        accepted_at = accepted_at or _now()
        return TransferTaskRecord(
            task_id=task_id,
            source_type="provider_share_entry",
            provider=share_provider_id(provider_id),
            source_identity=scoped_source_identity(self._native_identity(source_share_id, source_entry_ref), scope_root_ref),
            source_path=source_entry_path,
            target_type=target_type,
            target_cid=target_cid,
            transfer_mode=TransferMode.TARGET_NATIVE_UPLOAD,
            material_mode=MaterialMode.REJECT,
            source_stage=SourceStage.NATIVE,
            status=TaskStatus.PENDING,
            created_at=accepted_at,
            updated_at=accepted_at,
            source_share_id=source_share_id,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            source_secret_ref=secret_ref,
            allow_ordinary_upload=allow_ordinary_upload,
            source_password_required=bool(str(password or "").strip()) or scope_root_ref is not None,
            source_account_id=getattr(route, "source_account_id", None),
            target_account_id=getattr(route, "target_account_id", None),
            route_mode=getattr(route, "route_mode", None),
            route_revision=getattr(route, "route_revision", None),
            source_credential_revision=getattr(route, "source_credential_revision", None),
            target_credential_revision=getattr(route, "target_credential_revision", None),
        )

    @creation_scope(require_legacy=False)
    async def _create_native_batch(
        self,
        *,
        provider_id: str,
        source_share_id: str,
        source_entry_ref: str,
        source_entry_path: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
        options: RapidBatchOptions,
        requested_source_account_id: str | None,
        requested_target_account_id: str | None,
        scope_root_ref: str | None = None,
    ) -> RapidBatchSubmitReceipt:
        self._require_native_target(target_type)
        batch_id = f"netdisk-rapid-batch-{uuid.uuid4().hex}"
        route = await self._snapshot_route(batch_id, provider_id, requested_source_account_id, requested_target_account_id)
        secret_ref = await self._put_task_secret(batch_id, provider_id, password, owner_type="batch", scope_root_ref=scope_root_ref)
        accepted_at = _now()
        effective = build_effective_batch_options(self.global_options, options)
        batch = BatchTaskRecord(
            batch_id=batch_id,
            status=BatchStatus.PENDING,
            expansion_status=BatchExpansionStatus.PENDING,
            target_type=target_type,
            target_cid=target_cid,
            source_path=source_entry_path,
            created_at=accepted_at,
            updated_at=accepted_at,
            provider=share_provider_id(provider_id),
            source_type="provider_share_directory",
            source_share_id=source_share_id,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            source_secret_ref=secret_ref,
            source_account_id=getattr(route, "source_account_id", None),
            target_account_id=getattr(route, "target_account_id", None),
            route_mode=getattr(route, "route_mode", None),
            route_revision=getattr(route, "route_revision", None),
            source_credential_revision=getattr(route, "source_credential_revision", None),
            target_credential_revision=getattr(route, "target_credential_revision", None),
            recursive=effective.recursive,
            concurrency=effective.concurrency,
        )
        try:
            batch = await self.store.create_batch(batch)
            if self.batch_worker is not None and hasattr(self.batch_worker, "enqueue_batch"):
                await self.batch_worker.enqueue_batch(batch_id)
        except BaseException as original_error:
            await self._compensate_native_submission(owner_type="batch", owner_id=batch_id, record=batch, secret_ref=secret_ref, original_error=original_error)
            raise
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", None, 0, accepted_at)

    async def _snapshot_route(self, owner_id: str, provider_id: str, source_account_id: str | None, target_account_id: str | None):
        if self.route_resolver is None:
            return None
        return await self.route_resolver.snapshot_route(
            task_id=owner_id,
            provider_id=provider_id,
            requested_source_account_id=source_account_id,
            requested_target_account_id=target_account_id,
        )

    @staticmethod
    def _validate_retry_status(record):
        from services.netdisk_rapid.task_service import _RETRYABLE, _RUNNING

        if record.status is TaskStatus.SUCCESS:
            raise NetdiskRapidError("TASK_RETRY_NOT_ALLOWED", "successful task cannot be retried")
        if record.status in _RUNNING or record.status is TaskStatus.PENDING:
            raise NetdiskRapidError("TASK_ALREADY_RUNNING", "task is already running")
        if record.status not in _RETRYABLE:
            raise NetdiskRapidError("TASK_RETRY_NOT_ALLOWED", f"task status is not retryable: {record.status.value}")

    def _require_native_target(self, target_type):
        if getattr(self, "native_only", False) and target_type != "115_normal":
            raise NetdiskRapidError("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target")

    async def _put_task_secret(
        self, owner_id: str, provider_id: str, password: str | None, *, owner_type: Literal["task", "batch"] = "task", scope_root_ref: str | None = None
    ) -> str | None:
        normalized = str(password or "").strip()
        if not normalized and scope_root_ref is None:
            return None
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        initialize = getattr(self.task_secret_service.store, "initialize", None)
        if callable(initialize):
            await initialize()
        return await self.task_secret_service.put(
            owner_type=owner_type,
            owner_id=owner_id,
            provider_id=provider_id,
            secret=ShareAccessSecret(password=normalized or None, scope_root_ref=scope_root_ref),
            expires_at=_task_secret_expiry(),
        )

    @creation_scope(require_legacy=False)
    async def _restore_record_secret(self, record):
        if record.source_password is not None and record.source_secret_ref is None:
            if self.task_secret_service is None:
                return None
            provider_id = connection_provider_id(record.provider)
            secret_ref = await self.task_secret_service.put(
                owner_type="task",
                owner_id=record.task_id,
                provider_id=provider_id,
                secret=ShareAccessSecret(password=record.source_password),
                expires_at=_now().replace(microsecond=0) + timedelta(minutes=30),
            )
            record = await self.store.update_task(
                record.task_id,
                TransferTaskPatch(source_password=None, source_secret_ref=secret_ref, source_password_required=True),
            )
        if (
            record.source_password_required
            and not _has_local_delivery_material(record)
            and record.source_secret_ref is not None
            and self.task_secret_service is not None
        ):
            try:
                await self.task_secret_service.renew(
                    secret_ref=record.source_secret_ref,
                    owner_type="task",
                    owner_id=record.task_id,
                    provider_id=connection_provider_id(record.provider),
                    expires_at=_now().replace(microsecond=0) + timedelta(minutes=30),
                )
            except NetdiskRapidError as exc:
                if exc.code not in {"TASK_SECRET_EXPIRED", "TASK_SECRET_NOT_FOUND", "TASK_SECRET_OWNER_MISMATCH"}:
                    raise
                record = replace(record, source_secret_ref=None)
        if record.source_password_required and not _has_local_delivery_material(record) and (not record.source_secret_ref or self.task_secret_service is None):
            updated = await self.store.update_task(
                record.task_id,
                TransferTaskPatch(
                    status=TaskStatus.FAILED,
                    error_code="TASK_SECRET_UNAVAILABLE_AFTER_RESTART",
                    error_message="task secret is unavailable after restart; resubmit the task",
                ),
            )
            try:
                await self.store.append_attempt(
                    record.task_id,
                    TransferAttemptRecord(TransferMode.REJECT, phase="resume_failed", run_no=updated.run_no),
                )
            finally:
                if record.source_temp_resource_id is not None:
                    await self.store.release_temp_resource_owner(
                        record.source_temp_resource_id,
                        record.task_id,
                        self._resume_lifecycle_version(record.source_temp_resource_version),
                    )
            return None
        return record

    @staticmethod
    def _resume_lifecycle_version(value):
        from services.netdisk_rapid.task_service import _legacy_lifecycle_version

        return _legacy_lifecycle_version(value)

    async def _create_native_batch_child(
        self,
        *,
        batch: BatchTaskRecord,
        source_identity: str,
        source_path: str,
        target_cid: str,
        target_type: TargetType,
        source_share_id: str | None,
        source_entry_ref: str | None,
        source_entry_path: str | None,
    ) -> RapidSubmitReceipt:
        provider_id = connection_provider_id(batch.provider)
        share_id = source_share_id or batch.source_share_id
        entry_ref = source_entry_ref
        entry_path = source_entry_path or source_path
        if not share_id or not entry_ref or not entry_path:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native child locator is incomplete")
        task_id = f"netdisk-rapid-{uuid.uuid4().hex}"
        cloned_secret_ref: str | None = None
        created = False
        if batch.source_secret_ref:
            if self.task_secret_service is None:
                raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
            cloned_secret_ref = await self.task_secret_service.clone_for_task(
                source_ref=batch.source_secret_ref,
                source_owner_type="batch",
                source_owner_id=batch.batch_id,
                task_id=task_id,
                provider_id=provider_id,
                expires_at=_task_secret_expiry(),
            )
        accepted_at = _now()
        record = TransferTaskRecord(
            task_id=task_id,
            source_type="provider_share_entry",
            provider=batch.provider,
            source_identity=source_identity,
            source_path=entry_path,
            target_type=target_type,
            target_cid=target_cid,
            transfer_mode=TransferMode.TARGET_NATIVE_UPLOAD,
            material_mode=MaterialMode.REJECT,
            source_stage=SourceStage.NATIVE,
            status=TaskStatus.PENDING,
            created_at=accepted_at,
            updated_at=accepted_at,
            batch_id=batch.batch_id,
            source_share_id=share_id,
            source_entry_ref=entry_ref,
            source_entry_path=entry_path,
            source_secret_ref=cloned_secret_ref,
            source_password_required=cloned_secret_ref is not None,
            source_account_id=batch.source_account_id,
            target_account_id=batch.target_account_id,
            route_mode=batch.route_mode,
            route_revision=batch.route_revision,
            source_credential_revision=batch.source_credential_revision,
            target_credential_revision=batch.target_credential_revision,
        )
        try:
            await self.store.create_task(record)
            created = True
            await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.TARGET_NATIVE_UPLOAD, phase="submit", run_no=record.run_no))
            await self._enqueue(task_id)
        except BaseException as original_error:
            try:
                if created:
                    await self.store.delete_task(task_id)
            except BaseException as compensation_error:
                original_error.add_note(f"native child compensation failed: {type(compensation_error).__name__}")
            if cloned_secret_ref is not None and self.task_secret_service is not None:
                try:
                    await self.task_secret_service.delete(cloned_secret_ref)
                except BaseException as compensation_error:
                    original_error.add_note(f"native child secret compensation failed: {type(compensation_error).__name__}")
            raise
        return RapidSubmitReceipt(task_id, "task", "pending", accepted_at)

    @staticmethod
    def _native_identity(share_id: str, entry_ref: str) -> str:
        return f"native:{share_id}:{entry_ref}"

    @staticmethod
    def _legacy_share_identity(raw_url: str) -> str:
        import hashlib

        return f"share:{hashlib.sha256(raw_url.encode('utf-8')).hexdigest()[:24]}"


def _now() -> datetime:
    return datetime.now(UTC)


def _task_secret_expiry() -> datetime:
    return _now().replace(microsecond=0) + timedelta(minutes=30)


def _has_local_delivery_material(record) -> bool:
    if record.spool_path and record.spool_sha1:
        return True
    from services.netdisk_rapid.native.content import UploadCheckpoint

    checkpoint = UploadCheckpoint.from_json(record.upload_checkpoint_json)
    return checkpoint is not None and bool(checkpoint.target_file_id)
