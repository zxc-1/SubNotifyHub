"""Durable transfer children with verified targets and claim-bound recovery."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, replace
from typing import Protocol, runtime_checkable

from domain.media_workflows.acquisition import SourceCandidate, TransferReceipt, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, EpisodeKey, MediaEvidence
from domain.media_workflows.models import CommandContext, JobClaim, JobCommand
from domain.media_workflows.search import ResourceProvenance
from ports.media_workflows.drive import MediaDrivePort
from ports.media_workflows.transfer import TransferPort
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.library.footprints import BUSY_WAIT_MS, blocking_operation_in, operation_keys
from services.media_workflows.library.planner import cloud_identity, find_named
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.subscriptions import json_value
from services.media_workflows.subscriptions.checkpoints import subscription_step_key
from services.media_workflows.subscriptions.inventory import InventoryStore
from services.media_workflows.subscriptions.refetch import RefetchRenames

_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
_FENCE_ERRORS = {"LEASE_LOST", "TASK_TIMEOUT"}
_POLL_MS = 5_000
# Builds the account-native receive adapter that saves one claimed share file into the target drive.
ReceiveAdapterFactory = Callable[..., TransferPort]


@runtime_checkable
class _DispatchCheckedTransferPort(Protocol):
    async def ensure_submitted_with_dispatch_check(self, request: TransferRequest, before_submit: Callable[[], Awaitable[None]]) -> TransferReceipt: ...


def read_evidence(data: dict) -> MediaEvidence:
    return MediaEvidence(
        data["title"],
        data["year"],
        tuple(EpisodeKey(**item) for item in data["episodes"]),
        data["quality"],
        data["confidence"],
        tuple(data["reasons"]),
    )


def read_candidate(data: dict) -> SourceCandidate:
    return SourceCandidate(
        data["candidate_id"],
        data["provider_id"],
        data["source_ref"],
        data["secret_ref"],
        read_evidence(data["evidence"]),
        data["expected_size"],
        data["expected_sha1"],
        tuple(ResourceProvenance(**item) for item in data["provenance"]),
    )


def read_entry(data: dict) -> CloudEntry:
    return CloudEntry(**({"pickcode": None, "modified_at_ms": None} | data))


def operation_digest(value: dict) -> str:
    return hashlib.sha256(json_value(value).encode()).hexdigest()


class TransferCoordinator:
    def __init__(
        self,
        jobs: JobStore,
        receipts: ReceiptStore,
        drive: MediaDrivePort,
        secrets: SecretsStore,
        staging: StagingService,
        *,
        receive_factory: ReceiveAdapterFactory,
        rapid: TransferPort | None = None,
        capacity: Callable[[dict], Awaitable[None]] | None = None,
    ):
        self.receive_factory = receive_factory
        self.jobs = jobs
        self.receipts = receipts
        self.drive = drive
        self.secrets = secrets
        self.staging = staging
        self.rapid = rapid
        self.capacity = capacity
        self.db = receipts.db

    def register(self, registry: JobRegistry) -> None:
        registry.register("transfer.execute", self.handle, control=self.control)

    async def submit(self, claim: JobClaim, requests: Sequence[TransferRequest], *, effective_file_filter: dict | None = None) -> tuple[str, ...]:
        child_ids = []
        async with self.db.transaction() as tx:
            parent = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            input_data = json.loads(parent["input_json"])
            frozen = await self._frozen_subscription(tx, claim, input_data, effective_file_filter)
            context = CommandContext(
                **{key: parent[key] for key in ("actor_key", "origin", "request_id", "trace_id", "backend_instance_id")}, parent_trace_id=parent["trace_id"]
            )
            for request in requests:
                child_ids.append(await self._submit_one(tx, claim, parent, frozen, context, request))
            await self._record_dependencies(tx, claim, input_data, child_ids)
        return tuple(child_ids)

    @staticmethod
    async def _frozen_subscription(tx, claim: JobClaim, input_data: dict, effective_file_filter: dict | None) -> dict:
        frozen = input_data.get("subscription", {})
        if frozen and not input_data.get("refetch"):
            upgrade = await tx.fetchone(
                "SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?",
                (claim.job_id, "upgrade_inventory"),
            )
            if upgrade:
                baseline = json.loads(upgrade[0])["baseline"]
                frozen = {
                    **frozen,
                    "upgrade_baseline": baseline,
                    "refetch_excluded_file_ids": sorted({file["file_id"] for file in baseline.values()}),
                }
        if frozen and effective_file_filter is not None:
            frozen = {**frozen, "policy": {**frozen["policy"], "file_filter": effective_file_filter}}
        return frozen

    async def _submit_one(self, tx, claim: JobClaim, parent, frozen: dict, context: CommandContext, request: TransferRequest) -> str:
        mode = await self._transfer_mode(tx, parent, frozen, request)
        episodes = request.candidate.evidence.episodes
        scope = {
            "binding_id": request.target_binding_id,
            "target_root_id": request.target_parent_id,
            "media_type": episodes[0].media_type if episodes else None,
            "tmdb_id": episodes[0].tmdb_id if episodes else None,
        }
        private = {"request": asdict(request), "mode": mode, "scope": scope, "subscription": frozen, "task_timeout_seconds": None}
        prior = await self._existing_transfer(tx, claim, request, private, context)
        if prior:
            return prior["job_id"]
        receipt = await self.jobs.create_in(
            tx,
            JobCommand(
                "transfer.execute",
                request.operation_key,
                request.operation_key,
                private,
                parent["config_revision"],
                request.owner_key,
                context,
                parent_job_id=claim.job_id,
            ),
        )
        return receipt.job_id

    async def _transfer_mode(self, tx, parent, frozen: dict, request: TransferRequest) -> str:
        if request.owner_key != parent["owner_key"]:
            raise MediaWorkflowError("NOT_FOUND", "transfer would cross its media library scope")
        target = frozen.get("target")
        if target and (request.target_binding_id, request.target_parent_id) != (target["binding_id"], target["root_id"]):
            raise MediaWorkflowError("VALIDATION_ERROR", "transfer destination differs from the frozen target")
        binding = await tx.fetchone("SELECT provider_id FROM mw_bindings WHERE binding_id=?", (request.target_binding_id,))
        target_provider = binding["provider_id"] if binding else None
        if target_provider == request.candidate.provider_id and target_provider in {"pan115", "quark", "uc", "cloud189"}:
            mode = "pan115_receive" if target_provider == "pan115" else "native_receive"
        elif target_provider == "pan115":
            mode = "rapid"
        else:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "目标网盘不支持跨盘转存")
        if mode == "rapid" and (self.rapid is None or not frozen.get("policy", {}).get("enable_rapid", False)):
            raise MediaWorkflowError("RAPID_DISABLED_BY_POLICY", "this subscription cannot dispatch cross-drive transfer")
        return mode

    async def _existing_transfer(self, tx, claim: JobClaim, request: TransferRequest, private: dict, context: CommandContext):
        """Reuse the transfer this operation already created, an equal retained variant, or another acquisition of the same media."""
        prior = await tx.fetchone(
            """SELECT job_id,owner_key,input_json FROM mw_jobs WHERE kind='transfer.execute' AND dedupe_key=?""",
            (request.operation_key,),
        )
        if prior and (prior["owner_key"] != request.owner_key or json.loads(prior["input_json"])["request"] != json.loads(json_value(private["request"]))):
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "existing transfer operation has different evidence")
        if prior is None:
            prior = await self._retained_variant(tx, claim, request, private, context)
        if prior is None and request.candidate.evidence.episodes:
            prior = await self._concurrent_acquisition(tx, claim, request)
        return prior

    async def _retained_variant(self, tx, claim: JobClaim, request: TransferRequest, private: dict, context: CommandContext):
        retained = await tx.fetchall(
            """SELECT j.* FROM mw_jobs j WHERE j.kind='transfer.execute' AND j.parent_job_id=?
               AND json_extract(j.input_json,'$.request.candidate.candidate_id')=?
               AND (j.state NOT IN ('succeeded','cancelled','failed','partial_success')
                    OR (j.state IN ('failed','partial_success') AND EXISTS(
                        SELECT 1 FROM mw_operation_receipts r WHERE r.job_id=j.job_id
                        AND (r.state IN ('dispatched','unknown') OR (r.operation_key=j.dedupe_key AND r.state='confirmed')))))
               ORDER BY j.created_at_ms,j.job_id""",
            (claim.job_id, request.candidate.candidate_id),
        )
        expected = json.loads(json_value(private["request"]))
        expected.pop("operation_key")
        for previous in retained:
            old = json.loads(previous["input_json"])["request"]
            old.pop("operation_key")
            if old != expected:
                continue
            if previous["state"] in {"failed", "partial_success"}:
                await self.jobs.retry_in(tx, previous["job_id"], previous["revision"], context=context, owner_key=request.owner_key)
            return previous
        return None

    @staticmethod
    async def _concurrent_acquisition(tx, claim: JobClaim, request: TransferRequest):
        episodes = request.candidate.evidence.episodes
        # Wait for the other acquisition's facts before deciding whether this variant still needs a write.
        return await tx.fetchone(
            """SELECT job_id FROM mw_jobs WHERE owner_key=? AND kind='transfer.execute'
               AND json_extract(input_json,'$.scope.binding_id')=?
               AND json_extract(input_json,'$.scope.target_root_id')=?
               AND json_extract(input_json,'$.scope.media_type')=?
               AND json_extract(input_json,'$.scope.tmdb_id')=?
               AND parent_job_id<>?
               AND state IN ('queued','running','waiting_retry','waiting_external','waiting_review','reconciling','cancel_requested')
               ORDER BY created_at_ms,job_id LIMIT 1""",
            (request.owner_key, request.target_binding_id, request.target_parent_id, episodes[0].media_type, episodes[0].tmdb_id, claim.job_id),
        )

    async def _record_dependencies(self, tx, claim: JobClaim, input_data: dict, child_ids: list[str]) -> None:
        step_key = subscription_step_key("acquire", claim.attempt_no, input_data)
        step = await tx.fetchone(
            "SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?",
            (claim.job_id, step_key),
        )
        saved = json.loads(step[0]) if step else {}
        dependencies = list(dict.fromkeys([*saved.get("dependency_job_ids", []), *child_ids]))
        await self.jobs.checkpoint_in(tx, claim, step_key, {**saved, "dependency_job_ids": dependencies})

    @staticmethod
    def _request(execution: JobExecution) -> TransferRequest:
        raw = execution.job["input"]["request"]
        return TransferRequest(**{**raw, "candidate": read_candidate(raw["candidate"])})

    async def _reserve_binding(self, claim: JobClaim, binding: str) -> bool:
        """Hold the account against other jobs writing on it. Unknown outcomes are checked per write, on its own paths."""
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            other = await tx.fetchone(
                """SELECT 1 FROM mw_job_steps s JOIN mw_jobs j USING(job_id)
                   WHERE s.step_key='organization_binding' AND json_extract(s.checkpoint_json,'$.binding_id')=?
                     AND j.lease_until_ms>? AND j.job_id<>? LIMIT 1""",
                (binding, self.jobs.clock(), claim.job_id),
            )
            if other:
                return False
            await self.jobs.checkpoint_in(tx, claim, "organization_binding", {"binding_id": binding})
            return True

    async def _assert_path_settled_in(self, tx, claim: JobClaim, binding: str, keys) -> None:
        if await blocking_operation_in(tx, binding, claim.job_id, keys) is not None:
            raise MediaWorkflowError("CLOUD_PATH_BUSY", "目标位置还有别的操作结果没核实", retryable=True)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        claim = execution.claim
        request = self._request(execution)
        binding = request.target_binding_id
        if not await self._reserve_binding(claim, binding):
            return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + _POLL_MS, code="BINDING_BUSY")
        await self.drive.verify_binding(binding)
        prior = await self.receipts.get(request.operation_key)
        subscription = execution.job["input"]["subscription"]
        native_receive = execution.job["input"]["mode"] in {"pan115_receive", "native_receive"}
        stage_key = f"{request.operation_key}:stage"
        stage = None
        try:
            if (prior is None or prior["state"] == "prepared") and subscription:
                done, stage = await self._before_first_dispatch(claim, request, subscription, stage_key, native_receive=native_receive)
                if done is not None:
                    if (cleanup := await self._remove_stage(claim, request)) is not None:
                        done = replace(done, result={**done.result, "staging_cleanup": cleanup})
                    return done
            if native_receive:
                received = await self._native_receive(claim, request, subscription, stage, stage_key)
            else:
                received = await self._rapid_receipt(execution, request, control=False)
        except MediaWorkflowError as exc:
            if (pending := self._pending_outcome(exc.code)) is None:
                raise
            return pending
        cleanup = await self._remove_stage(claim, request)
        return await self._handled(claim, request, received, native_receive=native_receive, cleanup=cleanup)

    async def _before_first_dispatch(self, claim: JobClaim, request: TransferRequest, subscription: dict, stage_key: str, *, native_receive: bool):
        """Return a finished outcome when inventory already satisfies the episodes, plus any staging directory resolved on the way."""
        stage = None
        if native_receive:
            prior_stage = await self.receipts.get(stage_key)
            if prior_stage and prior_stage["state"] in {"dispatched", "unknown"}:
                # Resolve an earlier directory write before returning on another subscription's inventory.
                stage = await self.staging.ensure(claim, stage_key, request.target_binding_id, request.target_parent_id)
        episodes = request.candidate.evidence.episodes
        if episodes:
            inventory = await InventoryStore(self.db).inspect(subscription, drive=self.drive, required=episodes)
            if set(episodes) <= inventory.satisfying.keys():
                files = {inventory.satisfying[episode]["file_id"] for episode in episodes}
                return JobOutcome("succeeded", {"operation_key": request.operation_key, "outcome": "already_verified", "verified_files": len(files)}), stage
        if self.capacity:
            await self.capacity(subscription)
        return None, stage

    async def _native_receive(self, claim: JobClaim, request: TransferRequest, subscription: dict, stage, stage_key: str) -> TransferReceipt:
        if (ended := await self._ended_receive(request)) is not None:
            return ended
        adapter = self.receive_factory(self.drive, self.jobs, self.receipts, self.secrets, claim)
        if stage is None:
            stage = await self.staging.ensure(claim, stage_key, request.target_binding_id, request.target_parent_id)
        received = await adapter.ensure_submitted(replace(request, target_parent_id=stage.file_id))
        if received.state == "verified" and received.target:
            source = await self._refetch_source(claim, request, received.target, subscription)
            target = await self._promote(claim, request, source)
            received = replace(received, target=target)
        return received

    async def _ended_receive(self, request: TransferRequest) -> TransferReceipt | None:
        """A receive that was rejected, or whose file was already moved out; its staging folder can be gone by now."""
        key = request.operation_key
        received = await self.receipts.get(key)
        if received is not None and received["state"] == "rejected":
            return TransferReceipt(key, "failed", None, None, (received["receipt"] or {}).get("error_code") or "SHARE_RECEIVE_NOT_DISPATCHED")
        promoted = await self.receipts.get(f"{key}:promote")
        if promoted is not None and promoted["state"] == "confirmed":
            target = await self._promoted(read_entry(promoted["intent"]["entry"]), request.target_parent_id)
            return TransferReceipt(key, "verified", None, target, None)
        return None

    async def _remove_stage(self, claim: JobClaim, request: TransferRequest) -> dict | None:
        """Delete this transfer's staging folder once nothing of it is left there or can still land there.

        None while there is no such folder or a receive into it is unsettled; otherwise whether the folder was removed,
        or kept and why: it still holds something, the drive cannot remove it now, or the job may no longer send writes
        (cancelled, timed out or lost its lease). Cleanup never changes how the transfer itself ended.
        """
        key = request.operation_key
        stage = await self.receipts.get(f"{key}:stage")
        if stage is None or stage["state"] != "confirmed":
            return None
        received, promoted = await self.receipts.get(key), await self.receipts.get(f"{key}:promote")
        moved_out = promoted is not None and promoted["state"] == "confirmed"
        if received is not None and received["state"] not in {"prepared", "rejected"} and not moved_out:
            return None
        try:
            if await self.staging.remove_empty(claim, f"{key}:stage"):
                return {"state": "removed"}
            return {"state": "kept", "reason": "STAGING_DIRECTORY_NOT_EMPTY"}
        except MediaWorkflowError as exc:
            return {"state": "kept", "reason": exc.code}
        except OSError:
            return {"state": "kept", "reason": "UPSTREAM_ERROR"}

    def _pending_outcome(self, code: str) -> JobOutcome | None:
        if code == _UNKNOWN:
            return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + _POLL_MS, code=code)
        if code == "INVENTORY_UNAVAILABLE":
            return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + _POLL_MS, code=code)
        if code == "CLOUD_PATH_BUSY":
            return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + BUSY_WAIT_MS[code], code=code)
        return None

    async def _handled(
        self, claim: JobClaim, request: TransferRequest, received: TransferReceipt, *, native_receive: bool, cleanup: dict | None = None
    ) -> JobOutcome:
        staging = {"staging_cleanup": cleanup} if cleanup is not None else {}
        if received.state == "verified" and received.target:
            await self._record_verified(claim, request, received.target, native_receive=native_receive)
            return JobOutcome("succeeded", {"operation_key": request.operation_key, "target": cloud_identity(received.target), **staging})
        if received.state in {"failed", "cancelled"}:
            return JobOutcome(received.state, {"operation_key": request.operation_key, **staging} if staging else None, code=received.error_code)
        if received.state == "unknown":
            return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + _POLL_MS, code=received.error_code)
        return JobOutcome("waiting_external", available_at_ms=self.jobs.clock() + _POLL_MS)

    async def _rapid_receipt(self, execution: JobExecution, request: TransferRequest, *, control: bool, cancelled: bool = False) -> TransferReceipt:
        rapid = self.rapid
        if rapid is None:
            raise MediaWorkflowError("RAPID_DISABLED", "Rapid runtime is unavailable")
        key, claim = request.operation_key, execution.claim
        previous = await self.receipts.get(key)
        if previous and previous["state"] in {"confirmed", "rejected"}:
            result = previous["receipt"] or {}
            target = read_entry(result["target"]) if result.get("target") else None
            return TransferReceipt(key, result.get("state", "failed"), result.get("external_task_id"), target, result.get("error_code"))
        if previous and previous["state"] in {"dispatched", "unknown"}:
            receipt = await self._reconcile_rapid(execution, request, rapid, cancelled=cancelled)
        elif control:
            return TransferReceipt(key, "cancelled", None, None, None)
        else:
            intent = {
                "target_binding_id": request.target_binding_id,
                "target_parent_id": request.target_parent_id,
                "candidate_id": request.candidate.candidate_id,
                "expected_size": request.candidate.expected_size,
                "expected_sha1": request.candidate.expected_sha1,
                "allow_ordinary_upload": False,
            }
            async with self.db.transaction() as tx:
                await self._assert_path_settled_in(tx, claim, request.target_binding_id, operation_keys("rapid.transfer", intent))
                await self.jobs.checkpoint_in(tx, claim, "transfer", {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, "transfer", "rapid.transfer", intent, operation_digest(intent))
            await self.receipts.mark_dispatched(claim, key)
            receipt = await self._submit_rapid(claim, request, rapid, recovering=False)
            if receipt.state == "failed" and not receipt.external_task_id:
                return receipt
        if receipt.state in {"verified", "failed", "cancelled"}:
            await self.receipts.confirm(
                claim,
                key,
                {
                    "state": receipt.state,
                    "external_task_id": receipt.external_task_id,
                    "target": cloud_identity(receipt.target) if receipt.target else None,
                    "error_code": receipt.error_code,
                },
            )
        elif receipt.state == "unknown":
            await self.receipts.mark_unknown(claim, key, receipt.error_code or _UNKNOWN)
        return receipt

    async def _reconcile_rapid(self, execution: JobExecution, request: TransferRequest, rapid: TransferPort, *, cancelled: bool) -> TransferReceipt:
        key = request.operation_key
        if cancelled:
            return await rapid.request_cancel(key)
        observed = await rapid.reconcile(key)
        if (observed.state, observed.external_task_id, observed.error_code) != ("unknown", None, _UNKNOWN):
            return observed
        # A missing or reserved Rapid key cannot have a task yet. Reuse the durable media dispatch.
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim)
            stop = job["cancel_requested_at_ms"] is not None or job["error_code"] == "TASK_TIMEOUT"
        if stop:
            return await rapid.request_cancel(key)
        return await self._submit_rapid(execution.claim, request, rapid, recovering=True)

    async def _submit_rapid(self, claim: JobClaim, request: TransferRequest, rapid: TransferPort, *, recovering: bool) -> TransferReceipt:
        async def before_submit() -> None:
            async with self.db.transaction() as tx:
                job = await self.jobs.assert_fence(tx, claim)
                if job["cancel_requested_at_ms"] is not None or job["error_code"] == "TASK_TIMEOUT":
                    raise MediaWorkflowError("LEASE_LOST", "The job is no longer allowed to dispatch work")
                if job["state"] == "running":
                    await self.jobs.assert_fence(tx, claim, for_dispatch=True)

        try:
            if isinstance(rapid, _DispatchCheckedTransferPort):
                return await rapid.ensure_submitted_with_dispatch_check(request, before_submit)
            await before_submit()
            return await rapid.ensure_submitted(request)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            if exc.code in {
                "ACCOUNT_IDENTITY_CHANGED",
                "CREDENTIAL_UNAVAILABLE",
                "IDEMPOTENCY_CONFLICT",
                "VALIDATION_ERROR",
                "SOURCE_PROVIDER_UNSUPPORTED",
                "ACTION_NOT_SUPPORTED",
                "RAPID_DISABLED",
            }:
                if not recovering:
                    await self.receipts.reject(claim, request.operation_key, exc.code)
                return TransferReceipt(request.operation_key, "failed", None, None, exc.code)
            return TransferReceipt(request.operation_key, "unknown", None, None, exc.code)

    async def _refetch_source(self, claim, request, source, subscription):
        key = request.operation_key + ":refetch-name"
        renames = RefetchRenames(self.db, self.jobs, self.receipts, self.drive)
        prior = await self.receipts.get(key)
        if prior:
            return await renames.rename(claim, key, read_entry(prior["intent"]["before"]), prior["intent"]["after"]["name"])
        if not subscription.get("refetch_replacements"):
            return source
        occupied = await find_named(self.drive, source.binding_id, request.target_parent_id, source.name)
        if occupied is None:
            return source
        expected = next((file for file in subscription["refetch_replacements"] if file["file_id"] == occupied.file_id), None)
        if not expected or not RefetchRenames.matches(occupied, {**expected, "is_dir": False}):
            raise MediaWorkflowError("PATH_CONFLICT", "同名文件不属于本次重找的冻结旧版本")
        return await renames.rename(claim, key, source, renames.temporary_name(source.name, request.operation_key))

    async def _promote(self, claim: JobClaim, request: TransferRequest, source: CloudEntry) -> CloudEntry:
        key = f"{request.operation_key}:promote"
        binding, root = request.target_binding_id, request.target_parent_id
        receipt = await self.receipts.get(key)
        if receipt is not None and receipt["state"] == "confirmed":
            return await self._promoted(source, root)
        if receipt is None or receipt["state"] == "prepared":
            if await find_named(self.drive, binding, root, source.name):
                raise MediaWorkflowError("PATH_CONFLICT", "destination already contains the acquired filename")
            intent = {"binding_id": binding, "target_parent_id": root, "entry": cloud_identity(source)}
            async with self.db.transaction() as tx:
                await self._assert_path_settled_in(tx, claim, binding, operation_keys("transfer.promote", intent))
                await self.jobs.checkpoint_in(tx, claim, "promote", {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, "promote", "transfer.promote", intent, operation_digest(intent))
            await self.receipts.mark_dispatched(claim, key)
            try:
                await self.drive.move(binding, source.file_id, root, key)
            except (MediaWorkflowError, OSError) as exc:
                if getattr(exc, "code", "") in _FENCE_ERRORS:
                    raise
        return await self._confirm_promotion(claim, key, source, root)

    async def _confirm_promotion(self, claim: JobClaim, key: str, source: CloudEntry, root: str) -> CloudEntry:
        try:
            target = await self._promoted(source, root)
        except (MediaWorkflowError, OSError):
            await self.receipts.mark_unknown(claim, key, _UNKNOWN)
            raise MediaWorkflowError(_UNKNOWN, "transfer destination must be reconciled", retryable=True) from None
        await self.receipts.confirm(claim, key, {"target": cloud_identity(target)})
        return target

    async def reconcile_promotions(self, claim: JobClaim) -> None:
        rows = await self.db.fetchall(
            """SELECT operation_key,intent_json FROM mw_operation_receipts
               WHERE job_id=? AND kind='transfer.promote' AND state IN ('dispatched','unknown') ORDER BY operation_key""",
            (claim.job_id,),
        )
        for row in rows:
            intent = json.loads(row["intent_json"])
            await self._confirm_promotion(claim, row["operation_key"], read_entry(intent["entry"]), intent["target_parent_id"])

    async def _promoted(self, source: CloudEntry, root: str) -> CloudEntry:
        actual = await self.drive.stat(source.binding_id, source.file_id)
        if actual.is_dir or (actual.binding_id, actual.file_id, actual.parent_id, actual.name, actual.size, actual.sha1) != (
            source.binding_id,
            source.file_id,
            root,
            source.name,
            source.size,
            source.sha1,
        ):
            raise MediaWorkflowError(_UNKNOWN, "verified target could not be located at its destination")
        return actual

    async def _record_verified(self, claim: JobClaim, request: TransferRequest, target: CloudEntry, *, native_receive=False) -> None:
        if (target.binding_id, target.parent_id, target.is_dir) != (request.target_binding_id, request.target_parent_id, False):
            raise MediaWorkflowError("TRANSFER_VERIFICATION_FAILED", "transfer result is outside the frozen destination")
        expected_sha1, expected_size = request.candidate.expected_sha1, request.candidate.expected_size
        if (
            (not target.sha1 and not (native_receive and request.candidate.provider_id != "pan115" and expected_size is not None))
            or (expected_size is not None and target.size != expected_size)
            or (expected_sha1 is not None and (target.sha1 or "").casefold() != expected_sha1.casefold())
            or (request.candidate.provider_id == "pan115" and (expected_size is None or not expected_sha1))
        ):
            raise MediaWorkflowError("TRANSFER_VERIFICATION_FAILED", "transfer result lacks matching file size or hash")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            now = self.jobs.clock()
            await record_inventory_file(tx, target, request.candidate.evidence.episodes, now)

    async def control(self, execution: JobExecution) -> JobOutcome:
        request = self._request(execution)
        key, claim, state = request.operation_key, execution.claim, execution.job["state"]
        row = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (claim.job_id,))
        cancelled = row["cancel_requested_at_ms"] is not None
        timed_out = row["error_code"] == "TASK_TIMEOUT"
        try:
            if execution.job["input"]["mode"] == "rapid":
                result = await self._rapid_receipt(execution, request, control=True, cancelled=cancelled)
                if result.state not in {"verified", "failed", "cancelled"}:
                    return JobOutcome(state, available_at_ms=self.jobs.clock() + _POLL_MS, code=result.error_code)
            else:
                native = self.receive_factory(self.drive, self.jobs, self.receipts, self.secrets, claim)
                receipt = await self.receipts.get(key)
                if receipt and receipt["state"] in {"dispatched", "unknown"}:
                    observed = await native.reconcile(key)
                    if observed.state == "unknown":
                        return JobOutcome(state, available_at_ms=self.jobs.clock() + _POLL_MS, code=observed.error_code)
                renames = await self.db.fetchall(
                    """SELECT operation_key,intent_json FROM mw_operation_receipts
                       WHERE job_id=? AND kind='refetch.rename' AND state IN ('dispatched','unknown')""",
                    (claim.job_id,),
                )
                for rename in renames:
                    await RefetchRenames(self.db, self.jobs, self.receipts, self.drive).reconcile(
                        claim, rename["operation_key"], json.loads(rename["intent_json"])
                    )
                await self.reconcile_promotions(claim)
                if not receipt and await self.receipts.get(f"{key}:stage"):
                    await self.staging.ensure(claim, f"{key}:stage", request.target_binding_id, request.target_parent_id)
        except MediaWorkflowError as exc:
            if exc.code == _UNKNOWN:
                return JobOutcome(state, available_at_ms=self.jobs.clock() + _POLL_MS, code=exc.code)
            raise
        if cancelled:
            return JobOutcome("cancelled")
        if timed_out:
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued", available_at_ms=self.jobs.clock())


async def record_inventory_file(tx, target: CloudEntry, episodes: Sequence[EpisodeKey], now: int) -> None:
    await tx.execute(
        """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
           VALUES (?,?,?,?,0,?,?,?,?,?,'present') ON CONFLICT(binding_id,file_id) DO UPDATE SET parent_id=excluded.parent_id,
             name=excluded.name,is_dir=0,size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,
             modified_at_ms=excluded.modified_at_ms,verified_at_ms=excluded.verified_at_ms,state='present'""",
        (target.binding_id, target.file_id, target.parent_id, target.name, target.size, target.sha1, target.pickcode, target.modified_at_ms, now),
    )
    for episode in episodes:
        await tx.execute(
            """INSERT INTO mw_episode_files(binding_id,file_id,media_type,tmdb_id,season,episode,verified_at_ms)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET verified_at_ms=excluded.verified_at_ms""",
            (target.binding_id, target.file_id, episode.media_type, episode.tmdb_id, episode.season, episode.episode, now),
        )
