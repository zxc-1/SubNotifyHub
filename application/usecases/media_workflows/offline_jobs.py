"""Attach subscribers to one durable, shared offline acquisition Job."""

import json
from collections.abc import Callable
from dataclasses import asdict, replace

from domain.media_workflows.acquisition import CloudDownloadRequest, MagnetCandidate, normalize_infohash
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, EpisodeKey, JobClaim, JobCommand, MediaEvidence
from domain.media_workflows.search import SearchQuery
from ports.media_workflows.cloud_download import CloudDownloadPort, OfflineDrive
from services.media_workflows.acquisition.operations import AcquisitionOperations, offline_operation_key, require_free_space
from services.media_workflows.config import OfflineConfig
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.planner import cloud_identity
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore

# Builds the provider adapter that submits and verifies one claimed download.
OfflineAdapterFactory = Callable[..., CloudDownloadPort]


class OfflineJobs:
    def __init__(
        self,
        drive: OfflineDrive,
        jobs: JobStore,
        receipts: ReceiptStore,
        secrets: SecretsStore,
        external: ExternalTaskStore,
        staging: StagingService,
        *,
        adapter_factory: OfflineAdapterFactory,
    ) -> None:
        self.adapter_factory = adapter_factory
        self.drive = drive
        self.jobs = jobs
        self.receipts = receipts
        self.secrets = secrets
        self.external = external
        self.staging = staging
        self.operations = AcquisitionOperations(receipts.db)

    async def submit_or_attach(self, claim: JobClaim, request: CloudDownloadRequest) -> str:
        infohash = normalize_infohash(request.candidate.infohash)
        binding_id = request.target_binding_id
        operation_key = offline_operation_key(binding_id, infohash)
        async with self.receipts.db.transaction() as tx:
            parent = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            if parent["owner_key"] != request.owner_key:
                raise MediaWorkflowError("NOT_FOUND", "离线下载不属于当前授权库")
            existing = await self.operations.find(binding_id, infohash, tx=tx)
            if existing is not None:
                if existing["owner_key"] != request.owner_key:
                    raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "当前账号已有同一磁力下载")
                if existing["input"]["staging_parent_id"] != request.staging_parent_id:
                    raise MediaWorkflowError("TARGET_DESTINATION_CONFLICT", "同一磁力的共享下载与当前目标目录不一致")
                job_id = existing["job_id"]
            else:
                context = CommandContext(**{key: parent[key] for key in ("actor_key", "origin", "request_id", "trace_id", "backend_instance_id")})
                payload = {
                    "operation_key": operation_key,
                    "binding_id": binding_id,
                    "staging_parent_id": request.staging_parent_id,
                    "infohash": infohash,
                    "candidate_id": request.candidate.candidate_id,
                    "magnet_secret_ref": request.candidate.magnet_secret_ref,
                    "evidence": asdict(request.candidate.evidence),
                }
                if request.candidate.expected_file is not None:
                    payload["expected_file"] = request.candidate.expected_file
                if request.query is not None:
                    payload["query"] = asdict(request.query)
                job = await self.jobs.create_in(
                    tx,
                    JobCommand(
                        "acquisition.offline",
                        f"{binding_id}:{infohash}",
                        operation_key,
                        payload,
                        parent["config_revision"],
                        request.owner_key,
                        context,
                    ),
                )
                job_id = job.job_id
            step = await tx.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='offline_dependencies'", (claim.job_id,))
            ids = json.loads(step[0])["dependency_job_ids"] if step else []
            if job_id not in ids:
                if existing and existing["state"] == "failed" and existing["error_code"] in {"TARGET_SPACE_LOW", "TARGET_SPACE_UNKNOWN"}:
                    await self.jobs.retry_in(tx, job_id, existing["revision"], owner_key=request.owner_key)
                await self.jobs.checkpoint_in(tx, claim, "offline_dependencies", {"dependency_job_ids": [*ids, job_id]})
            return job_id

    def _adapter(self, claim: JobClaim, polling: OfflineConfig) -> CloudDownloadPort:
        return self.adapter_factory(self.drive, self.jobs, self.receipts, self.secrets, self.external, claim, polling=polling)

    @staticmethod
    def _polling(job: dict) -> OfflineConfig:
        return OfflineConfig.model_validate(job["config_snapshot"].get("offline", {}))

    def _request(self, job: dict) -> CloudDownloadRequest:
        args = job["input"]
        evidence = args["evidence"]
        candidate = MagnetCandidate(
            args["candidate_id"],
            args["infohash"],
            args["magnet_secret_ref"],
            MediaEvidence(
                evidence["title"],
                evidence["year"],
                tuple(EpisodeKey(**row) for row in evidence["episodes"]),
                evidence["quality"],
                evidence["confidence"],
                tuple(evidence["reasons"]),
            ),
            (),
            expected_file=args.get("expected_file"),
        )
        query = SearchQuery(**args["query"]) if args.get("query") else None
        return CloudDownloadRequest(args["operation_key"], candidate, args["binding_id"], args["staging_parent_id"], job["context"]["owner_key"], query=query)

    @staticmethod
    def _result(receipt) -> dict:
        return {
            "operation_key": receipt.operation_key,
            "remote_state": receipt.remote_state,
            "infohash": receipt.infohash,
            "output_complete": receipt.output_complete,
            "targets": [cloud_identity(target) for target in receipt.targets],
            "parent_names_by_file": receipt.parent_names_by_file,
            "external_task_id": receipt.external_task_id,
        }

    async def _poll_schedule(self, key: str) -> dict:
        tracking = await self.external.get(key)
        return (tracking["receipt"] or {}) if tracking else {}

    async def handle(self, execution: JobExecution) -> JobOutcome:
        claim = execution.claim
        request = self._request(execution.job)
        polling = self._polling(execution.job)
        key = request.operation_key
        operation = await self.receipts.get(key)
        schedule = await self._poll_schedule(key)
        due = schedule.get("next_check_ms", 0)
        if operation and operation["state"] in {"prepared", "dispatched", "unknown"} and due > self.jobs.clock():
            return JobOutcome("waiting_external", execution.job.get("result"), available_at_ms=due, code=schedule.get("error_code"))
        await self.drive.verify_binding(request.target_binding_id)
        if operation is None or operation["state"] == "prepared":
            stage_receipt = await self.receipts.get(f"{key}:stage")
            if stage_receipt and stage_receipt["state"] in {"dispatched", "unknown"}:
                return JobOutcome("reconciling", available_at_ms=self.jobs.clock(), code="OPERATION_OUTCOME_UNKNOWN")
            minimum = await self.operations.minimum_free_bytes(claim.job_id)
            if minimum is not None:
                await require_free_space(self.drive, request.target_binding_id, minimum)
        try:
            stage = await self.staging.ensure(claim, f"{key}:stage", request.target_binding_id, request.staging_parent_id)
        except MediaWorkflowError as exc:
            if exc.code == "OPERATION_OUTCOME_UNKNOWN":
                return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + polling.poll_delay_ms(), code=exc.code)
            raise
        receipt = await self._adapter(claim, polling).ensure_submitted(replace(request, staging_parent_id=stage.file_id))
        if receipt.state == "verified":
            return JobOutcome("succeeded", self._result(receipt))
        if receipt.state == "failed":
            return JobOutcome("failed", self._result(receipt), code=receipt.error_code)
        if receipt.remote_state == "preexisting":
            return JobOutcome("waiting_review", self._result(receipt), code=receipt.error_code)
        schedule = await self._poll_schedule(key)
        return JobOutcome(
            "waiting_external",
            self._result(receipt),
            available_at_ms=schedule.get("next_check_ms", self.jobs.clock() + polling.poll_delay_ms()),
            code=receipt.error_code,
        )

    async def reconcile(self, claim: JobClaim):
        job = await self.jobs.execution_details(claim)
        return await self._adapter(claim, self._polling(job)).reconcile(job["input"]["operation_key"])

    async def control(self, execution: JobExecution) -> JobOutcome:
        claim = execution.claim
        request = self._request(execution.job)
        polling = self._polling(execution.job)
        review_after_ms = polling.review_after_seconds * 1000
        key = request.operation_key
        async with self.receipts.db.transaction() as tx:
            state = await self.jobs.assert_fence(tx, claim)
        cancelled = state["cancel_requested_at_ms"] is not None
        now = self.jobs.clock()
        operation = await self.receipts.get(key)
        if operation is None or operation["state"] == "prepared":
            schedule = await self._poll_schedule(key)
            due = schedule.get("next_check_ms", 0)
            if not cancelled and due > now:
                return JobOutcome(execution.job["state"], execution.job.get("result"), available_at_ms=due, code=schedule.get("error_code"))
            stage = await self.receipts.get(f"{key}:stage")
            if stage is not None and stage["state"] in {"dispatched", "unknown"}:
                try:
                    await self.staging.ensure(claim, f"{key}:stage", request.target_binding_id, request.staging_parent_id)
                except MediaWorkflowError as exc:
                    if exc.code != "OPERATION_OUTCOME_UNKNOWN":
                        raise
                    if now - state["created_at_ms"] >= review_after_ms:
                        return JobOutcome("waiting_review", code=exc.code)
                    return JobOutcome(execution.job["state"], available_at_ms=now + polling.poll_delay_ms(), code=exc.code)
            return JobOutcome("cancelled" if cancelled else "queued", available_at_ms=now)

        receipt = await self._adapter(claim, polling).reconcile(key)
        result = self._result(receipt)
        if receipt.state in {"verified", "failed"}:
            if cancelled:
                return JobOutcome("cancelled", result)
            return JobOutcome("queued", result, available_at_ms=now)
        schedule = await self._poll_schedule(key)
        last_progress_at_ms = schedule.get("last_progress_at_ms")
        if now - (last_progress_at_ms if type(last_progress_at_ms) is int else state["created_at_ms"]) >= review_after_ms:
            return JobOutcome("waiting_review", result, code=receipt.error_code or "OFFLINE_POLL_EXPIRED")
        due = schedule.get("next_check_ms", 0)
        return JobOutcome(execution.job["state"], result, available_at_ms=due if due > now else now + polling.poll_delay_ms(), code=receipt.error_code)
