"""Submit Rapid transfers using durable operation keys, then verify the real target."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from hmac import compare_digest
from typing import TYPE_CHECKING

from domain.media_workflows.acquisition import TransferReceipt, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.credentials import CREDENTIAL_SOURCE, assert_same_principal
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.secrets import SecretsStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import connection_provider_id

if TYPE_CHECKING:
    from services.netdisk_rapid.facade import NetdiskRapidFacade

_VERIFICATION_ERROR = "TRANSFER_VERIFICATION_FAILED"
_TARGET_ACCOUNT = "pan115"
_SOURCE_FIELDS = ("share_id", "entry_ref", "entry_path")


def _received_fields(request: TransferRequest, intent: dict) -> tuple:
    """Return the request's identity fields after checking them against the durable intent."""
    expected = (intent["owner_key"], intent["binding_id"], intent["target_parent_id"], intent.get("expected_size"), _sha1(intent.get("expected_sha1")))
    received = (
        request.owner_key,
        request.target_binding_id,
        request.target_parent_id,
        request.candidate.expected_size,
        _sha1(request.candidate.expected_sha1),
    )
    if received != expected or intent.get("candidate_id", request.candidate.candidate_id) != request.candidate.candidate_id:
        raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "media transfer request differs from the durable operation intent")
    return received


def _rapid_source(candidate) -> tuple[str, str | None]:
    """Return the Rapid source provider and optional share directory scope of a verified share file."""
    source = candidate.source_ref
    try:
        provider = connection_provider_id(candidate.provider_id)
    except NetdiskRapidError:
        raise MediaWorkflowError("SOURCE_PROVIDER_UNSUPPORTED", "Rapid does not support this source provider") from None
    if provider == "pan115":
        raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "115 share transfers require the native receive engine")
    if not all(isinstance(source.get(key), str) and source[key] for key in _SOURCE_FIELDS):
        raise MediaWorkflowError("VALIDATION_ERROR", "Rapid requires a verified share file reference")
    scope_root_ref = source.get("scope_root_ref")
    if scope_root_ref is not None and (provider != "aliyun" or not isinstance(scope_root_ref, str) or not scope_root_ref or not candidate.secret_ref):
        raise MediaWorkflowError("VALIDATION_ERROR", "Rapid requires a verified share directory scope")
    return provider, scope_root_ref


class RapidTransferAdapter:
    def __init__(
        self,
        facade: NetdiskRapidFacade,
        store: ExternalTaskStore,
        secrets: SecretsStore,
        drive: MediaDrivePort,
        *,
        verify_target: Callable[[str], Awaitable[tuple[str, str]]] | None = None,
    ):
        self.facade = facade
        self.store = store
        self.secrets = secrets
        self.drive = drive
        self.verify_target = verify_target

    async def _target_proof(self, binding_id: str) -> tuple[str, str]:
        principal = await self.drive.verify_binding(binding_id)
        binding = await self.store.binding(binding_id)
        if binding["state"] != "verified":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "media target binding is unavailable")
        assert_same_principal(binding["principal_digest"], principal)
        if self.verify_target is not None:
            return await self.verify_target(binding_id)
        account = _TARGET_ACCOUNT
        expected = binding["credential_ref"]
        if not expected.startswith(CREDENTIAL_SOURCE + ":"):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "Rapid target account lacks binding identity evidence")
        try:
            fingerprint = await self.facade.target_credential_fingerprint(account)
        except NetdiskRapidError as exc:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "Rapid target account credentials are unavailable") from exc
        if not compare_digest(expected, f"{CREDENTIAL_SOURCE}:{fingerprint}"):
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "Rapid target credential does not match the verified binding")
        return account, fingerprint

    @staticmethod
    def _key(operation_key: str) -> str:
        return "media:" + operation_key

    async def ensure_submitted(self, request: TransferRequest) -> TransferReceipt:
        return await self.ensure_submitted_with_dispatch_check(request, None)

    async def _share_password(self, candidate, scope_root_ref: str | None, ready: bool) -> str | None:
        if not candidate.secret_ref or ready:
            return None
        secret = await self.secrets.get(candidate.secret_ref, purpose="share_access", owner_ref=candidate.candidate_id, now_ms=wall_time_ms())
        password = secret.get("password")
        if secret.get("scope_root_ref") != scope_root_ref:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "Rapid share directory scope is unavailable")
        if password is not None and not isinstance(password, str):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "Rapid share credential is invalid")
        return password

    async def _submission_failed(self, operation_key: str, intent: dict, exc: NetdiskRapidError) -> TransferReceipt:
        if exc.code == "IDEMPOTENCY_CONFLICT":
            raise MediaWorkflowError(exc.code, "Rapid request key matches a different frozen payload") from None
        if exc.code == "TASK_SUBMISSION_CANCELLED":
            return TransferReceipt(operation_key, "cancelled", None, None, None)
        observed = await self.facade.get_submission_by_key(self._key(operation_key))
        if observed and observed["state"] == "ready":
            return await self._reconcile(operation_key, intent, observed)
        raise MediaWorkflowError(exc.code, "Rapid transfer submission was rejected") from None

    async def ensure_submitted_with_dispatch_check(self, request: TransferRequest, before_submit: Callable[[], Awaitable[None]] | None) -> TransferReceipt:
        operation_key = request.operation_key
        intent = await self.store.intent(operation_key)
        received = _received_fields(request, intent)
        if intent["cancel_requested"]:
            return await self.request_cancel(operation_key)
        if intent["state"] == "rejected":
            raise MediaWorkflowError("INVALID_STATE", "rejected media transfer cannot be submitted again")
        candidate = request.candidate
        source = candidate.source_ref
        provider, scope_root_ref = _rapid_source(candidate)
        key = self._key(operation_key)
        existing = await self.facade.get_submission_by_key(key)
        if existing and existing["state"] == "cancelled":
            return TransferReceipt(operation_key, "cancelled", None, None, None)
        ready = bool(existing and existing["state"] == "ready")
        if ready:
            account, fingerprint = existing["route_snapshot"]["target_account_id"], None
        else:
            account, fingerprint = await self._target_proof(request.target_binding_id)
        password = await self._share_password(candidate, scope_root_ref, ready)
        source_account = source.get("requested_source_account_id")
        if source_account is not None and (not isinstance(source_account, str) or not source_account):
            raise MediaWorkflowError("VALIDATION_ERROR", "invalid Rapid source account reference")
        digest = hashlib.sha256(
            json.dumps(
                [provider, *(source[key] for key in _SOURCE_FIELDS), source_account, candidate.secret_ref, *received, account, False],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        saved = await self.store.get(operation_key)
        # Credential reads can yield while the media job is being cancelled.
        intent = await self.store.intent(operation_key)
        if intent["cancel_requested"]:
            return await self.request_cancel(operation_key)
        if intent["state"] == "rejected":
            raise MediaWorkflowError("INVALID_STATE", "rejected media transfer cannot be submitted again")
        if saved and not ready:
            return await self.reconcile(operation_key)
        if before_submit is not None:
            await before_submit()
        try:
            scope = {"scope_root_ref": scope_root_ref} if scope_root_ref is not None else {}
            await self.facade.submit_native_entry_idempotent(
                request_key=key,
                payload_digest=digest,
                provider_id=provider,
                source_share_id=source["share_id"],
                source_entry_ref=source["entry_ref"],
                source_entry_path=source["entry_path"],
                password=password,
                target_cid=request.target_parent_id,
                target_type="115_normal",
                requested_source_account_id=source_account,
                requested_target_account_id=account,
                allow_ordinary_upload=False,
                target_credential_fingerprint=fingerprint,
                **scope,
            )
        except NetdiskRapidError as exc:
            return await self._submission_failed(operation_key, intent, exc)
        return await self.reconcile(operation_key)

    async def reconcile(self, operation_key: str) -> TransferReceipt:
        intent = await self.store.intent(operation_key)
        row = await self.facade.get_submission_by_key(self._key(operation_key))
        return await self._reconcile(operation_key, intent, row)

    async def request_cancel(self, operation_key: str) -> TransferReceipt:
        intent = await self.store.intent(operation_key)
        key = self._key(operation_key)
        row = await self.facade.cancel_submission_by_key(key)
        if row["state"] != "ready":
            return await self._reconcile(operation_key, intent, row)
        await self._check_task_reference(operation_key, row["task_id"])
        try:
            await self.facade.cancel_task(row["task_id"])
        except NetdiskRapidError as exc:
            if exc.code != "TASK_NOT_FOUND":
                raise MediaWorkflowError(exc.code, "Rapid cancellation needs reconciliation") from None
        return await self._reconcile(operation_key, {**intent, "cancel_requested": True}, await self.facade.get_submission_by_key(key))

    async def _check_task_reference(self, operation_key: str, external_task_id: str) -> dict | None:
        saved = await self.store.get(operation_key)
        if saved and (saved["engine"] != "rapid" or saved["external_task_id"] != external_task_id):
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "Rapid submission does not match the media operation")
        return saved

    async def _reconcile(self, operation_key: str, intent: dict, row: dict | None) -> TransferReceipt:
        if row is None or row["state"] != "ready":
            saved = await self.store.get(operation_key)
            if saved:
                return TransferReceipt(operation_key, "unknown", saved["external_task_id"], None, "OPERATION_OUTCOME_UNKNOWN")
            if row and row["state"] == "cancelled":
                return TransferReceipt(operation_key, "cancelled", None, None, None)
            return TransferReceipt(operation_key, "unknown", None, None, "OPERATION_OUTCOME_UNKNOWN")
        external_task_id, remote_state = row["task_id"], row["task_status"]
        saved = await self._check_task_reference(operation_key, external_task_id)
        cancelled = bool(intent["cancel_requested"] or (saved and (saved["receipt"] or {}).get("cancel_requested")))
        target = None
        error_code = None
        if remote_state in {"success", "cancelled", "cancel_requested"}:
            target = await self._verified_target(intent, row)
        if remote_state == "cancelled" or (cancelled and remote_state == "success"):
            state = "cancelled"
        elif remote_state == "success":
            state = "verified" if target else "unknown"
            error_code = None if target else _VERIFICATION_ERROR
        elif remote_state in {"failed", "skipped", "deleted"}:
            state, error_code = "failed", row.get("error_code") or "RAPID_TRANSFER_FAILED"
        else:
            state = "accepted" if remote_state == "pending" else "running"
        receipt = {"remote_state": remote_state, "error_code": error_code, "cancel_requested": cancelled}
        if target:
            receipt["target" if state == "verified" else "late_target"] = {
                "binding_id": target.binding_id,
                "file_id": target.file_id,
                "parent_id": target.parent_id,
                "size": target.size,
                "sha1": target.sha1,
            }
        await self.store.observe(operation_key, external_task_id, state=state, receipt=receipt)
        return TransferReceipt(operation_key, state, external_task_id, target, error_code)

    async def _verified_target(self, intent: dict, row: dict) -> CloudEntry | None:
        target = row.get("target")
        parent = intent["target_parent_id"]
        if not (
            target
            and target.get("reused") is True
            and target.get("file_id")
            and target.get("parent_id") == row.get("target_parent_id") == parent
            and type(target.get("size")) is int
            and target["size"] >= 0
            and _sha1(target.get("sha1"))
        ):
            return None
        binding_id = intent["binding_id"]
        try:
            principal = await self.drive.verify_binding(binding_id)
            binding = await self.store.binding(binding_id)
            assert_same_principal(binding["principal_digest"], principal)
            file = await self.drive.stat(binding_id, target["file_id"])
        except MediaWorkflowError:
            return None
        digest = _sha1(file.sha1)
        if (
            file.is_dir
            or (file.binding_id, file.file_id, file.parent_id) != (binding_id, target["file_id"], parent)
            or file.size != target["size"]
            or digest != _sha1(target["sha1"])
            or (intent.get("expected_size") is not None and file.size != intent["expected_size"])
            or (intent.get("expected_sha1") is not None and digest != _sha1(intent["expected_sha1"]))
        ):
            return None
        return file


def _sha1(value: object) -> str | None:
    if isinstance(value, str) and len(value) == 40 and all(character in "0123456789abcdefABCDEF" for character in value):
        return value.lower()
    return None
