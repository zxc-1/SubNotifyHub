"""Apply task and batch patches to stored netdisk rapid records; shared by the in-memory and SQLite stores."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from services.netdisk_rapid.models import (
    UNSET_PATCH_VALUE,
    BatchTaskPatch,
    BatchTaskRecord,
    SourceDisposition,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.sanitization import redact_sensitive_text


def _now() -> datetime:
    return datetime.now(UTC)


def _non_negative_int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return max(0, value)


def _apply_task_patch(record: TransferTaskRecord, patch: TransferTaskPatch) -> TransferTaskRecord:
    generic_disposition = patch.source_disposition
    generic_resource_id = patch.source_temp_resource_id
    if patch.owned_temp_resource_id is not UNSET_PATCH_VALUE and patch.owned_temp_resource_id:
        if generic_disposition is UNSET_PATCH_VALUE:
            generic_disposition = SourceDisposition.OWNED_TEMPORARY
        if generic_resource_id is UNSET_PATCH_VALUE:
            generic_resource_id = patch.owned_temp_resource_id
    generic_operation = patch.openlist_transfer_operation
    generic_task_id = patch.openlist_transfer_task_id
    generic_source_path = patch.openlist_transfer_source_path
    generic_target_path = patch.openlist_transfer_target_path
    generic_retry_requested = patch.openlist_transfer_retry_requested
    updated = replace(
        record,
        status=patch.status if patch.status is not None else record.status,
        provider=patch.provider if patch.provider is not None else record.provider,
        transfer_mode=patch.transfer_mode if patch.transfer_mode is not None else record.transfer_mode,
        material_mode=patch.material_mode if patch.material_mode is not None else record.material_mode,
        source_stage=patch.source_stage if patch.source_stage is not None else record.source_stage,
        progress_bytes=_non_negative_int(patch.progress_bytes) if patch.progress_bytes is not None else record.progress_bytes,
        total_bytes=_non_negative_int(patch.total_bytes) if patch.total_bytes is not None else record.total_bytes,
        error_code=patch.error_code if patch.error_code is not UNSET_PATCH_VALUE else record.error_code,
        error_message=(
            redact_sensitive_text(patch.error_message)
            if isinstance(patch.error_message, str)
            else (None if patch.error_message is None else record.error_message)
        ),
        run_no=record.run_no + 1 if patch.increment_run_no else record.run_no,
        updated_at=patch.updated_at or _now(),
        pending_reason=patch.pending_reason if patch.pending_reason is not UNSET_PATCH_VALUE else record.pending_reason,
        pending_name=patch.pending_name if patch.pending_name is not UNSET_PATCH_VALUE else record.pending_name,
        owned_temp_resource_id=(patch.owned_temp_resource_id if patch.owned_temp_resource_id is not UNSET_PATCH_VALUE else record.owned_temp_resource_id),
        source_disposition=(generic_disposition if generic_disposition is not UNSET_PATCH_VALUE else record.source_disposition),
        source_temp_resource_id=(generic_resource_id if generic_resource_id is not UNSET_PATCH_VALUE else record.source_temp_resource_id),
        source_temp_resource_version=(
            patch.source_temp_resource_version if patch.source_temp_resource_version is not UNSET_PATCH_VALUE else record.source_temp_resource_version
        ),
        openlist_transfer_operation=(generic_operation if generic_operation is not UNSET_PATCH_VALUE else record.openlist_transfer_operation),
        openlist_transfer_task_id=(generic_task_id if generic_task_id is not UNSET_PATCH_VALUE else record.openlist_transfer_task_id),
        openlist_transfer_source_path=(generic_source_path if generic_source_path is not UNSET_PATCH_VALUE else record.openlist_transfer_source_path),
        openlist_transfer_target_path=(generic_target_path if generic_target_path is not UNSET_PATCH_VALUE else record.openlist_transfer_target_path),
        openlist_transfer_retry_requested=(generic_retry_requested if generic_retry_requested is not None else record.openlist_transfer_retry_requested),
        source_password=(patch.source_password if patch.source_password is not UNSET_PATCH_VALUE else record.source_password),
        source_password_required=(patch.source_password_required if patch.source_password_required is not None else record.source_password_required),
        source_secret_ref=(patch.source_secret_ref if patch.source_secret_ref is not UNSET_PATCH_VALUE else record.source_secret_ref),
        source_share_id=(patch.source_share_id if patch.source_share_id is not UNSET_PATCH_VALUE else record.source_share_id),
        source_entry_ref=(patch.source_entry_ref if patch.source_entry_ref is not UNSET_PATCH_VALUE else record.source_entry_ref),
        source_entry_path=(patch.source_entry_path if patch.source_entry_path is not UNSET_PATCH_VALUE else record.source_entry_path),
        source_account_id=(patch.source_account_id if patch.source_account_id is not UNSET_PATCH_VALUE else record.source_account_id),
        target_account_id=(patch.target_account_id if patch.target_account_id is not UNSET_PATCH_VALUE else record.target_account_id),
        route_mode=(patch.route_mode if patch.route_mode is not UNSET_PATCH_VALUE else record.route_mode),
        route_revision=(patch.route_revision if patch.route_revision is not UNSET_PATCH_VALUE else record.route_revision),
        source_credential_revision=(
            patch.source_credential_revision if patch.source_credential_revision is not UNSET_PATCH_VALUE else record.source_credential_revision
        ),
        target_credential_revision=(
            patch.target_credential_revision if patch.target_credential_revision is not UNSET_PATCH_VALUE else record.target_credential_revision
        ),
        upload_checkpoint_json=(patch.upload_checkpoint_json if patch.upload_checkpoint_json is not UNSET_PATCH_VALUE else record.upload_checkpoint_json),
        allow_ordinary_upload=(patch.allow_ordinary_upload if patch.allow_ordinary_upload is not UNSET_PATCH_VALUE else record.allow_ordinary_upload),
        spool_path=(patch.spool_path if patch.spool_path is not UNSET_PATCH_VALUE else record.spool_path),
        spool_sha1=(patch.spool_sha1 if patch.spool_sha1 is not UNSET_PATCH_VALUE else record.spool_sha1),
    )
    return updated


def _apply_batch_patch(record: BatchTaskRecord, patch: BatchTaskPatch) -> BatchTaskRecord:
    return replace(
        record,
        status=patch.status if patch.status is not None else record.status,
        expansion_status=patch.expansion_status if patch.expansion_status is not None else record.expansion_status,
        total_count=_non_negative_int(patch.total_count) if patch.total_count is not None else record.total_count,
        discovered_count=_non_negative_int(patch.discovered_count) if patch.discovered_count is not None else record.discovered_count,
        runnable_count=_non_negative_int(patch.runnable_count) if patch.runnable_count is not None else record.runnable_count,
        success_count=_non_negative_int(patch.success_count) if patch.success_count is not None else record.success_count,
        failed_count=_non_negative_int(patch.failed_count) if patch.failed_count is not None else record.failed_count,
        skipped_count=_non_negative_int(patch.skipped_count) if patch.skipped_count is not None else record.skipped_count,
        running_count=_non_negative_int(patch.running_count) if patch.running_count is not None else record.running_count,
        cancelled_count=_non_negative_int(patch.cancelled_count) if patch.cancelled_count is not None else record.cancelled_count,
        total_bytes=_non_negative_int(patch.total_bytes) if patch.total_bytes is not None else record.total_bytes,
        processed_bytes=_non_negative_int(patch.processed_bytes) if patch.processed_bytes is not None else record.processed_bytes,
        cursor=patch.cursor if patch.cursor is not None else record.cursor,
        source_secret_ref=(patch.source_secret_ref if patch.source_secret_ref is not UNSET_PATCH_VALUE else record.source_secret_ref),
        error_code=patch.error_code if patch.error_code is not UNSET_PATCH_VALUE else record.error_code,
        error_message=(
            redact_sensitive_text(patch.error_message)
            if isinstance(patch.error_message, str)
            else (None if patch.error_message is None else record.error_message)
        ),
        run_no=record.run_no + 1 if patch.increment_run_no else record.run_no,
        updated_at=patch.updated_at or _now(),
    )
