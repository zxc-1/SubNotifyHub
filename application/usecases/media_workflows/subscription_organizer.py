"""Organize the files a subscription run received, driven by a confirmed analysis of them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from application.usecases.media_workflows.subscription_steps import _POLL_MS, attempt_phase, saved_steps
from application.usecases.media_workflows.transfer_jobs import operation_digest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey
from domain.media_workflows.models import JobCommand
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.job_errors import recorded_error_code
from services.media_workflows.stores.jobs import JobStore

if TYPE_CHECKING:
    from application.usecases.media_workflows.plans import PlanCommands
    from services.media_workflows.stores.plans import PlanStore


class SubscriptionOrganizer:
    """Use a confirmed analysis of the acquired files to drive T09 jobs."""

    def __init__(self, analyses: AnalysisStore, plans: PlanStore, commands: PlanCommands, jobs: JobStore):
        self.analyses, self.plans, self.commands, self.jobs = analyses, plans, commands, jobs

    async def __call__(self, execution: JobExecution, item: dict, files: dict[EpisodeKey, dict]) -> JobOutcome | None:
        args = execution.job["input"]
        profile = args.get("target_snapshot", {}).get("strm_profile") or {}
        ref = args.get("analysis_ref") or args.get("automatic_analysis_ref") or profile.get("analysis_ref")
        if not ref:
            return self._review("ANALYSIS_REVIEW_REQUIRED")
        stored = saved_steps(execution).get("organize", {})
        step_key = attempt_phase(execution, "organize")
        if stored.get("analysis_ref") != ref:
            stored = {}
        if execute_id := stored.get("execute_job_id"):
            return await self._executed(item, execute_id)
        if build_id := stored.get("build_job_id"):
            return await self._execute_built(execution, item, ref, step_key, build_id)
        remaining = await self._unorganized_matches(item, ref, files)
        if isinstance(remaining, JobOutcome):
            return remaining
        if not remaining:
            return None
        return await self._build(execution, item, ref, step_key, remaining)

    async def _executed(self, item: dict, execute_id: str) -> JobOutcome | None:
        result = await self.jobs.get(execute_id, owner_key=item["owner_key"])
        if result["state"] == "succeeded":
            return None
        if result["state"] in TERMINAL_JOB_STATES | {"waiting_review"}:
            return self._review(recorded_error_code(result) or "ANALYSIS_REVIEW_REQUIRED")
        return self._wait(execute_id)

    async def _execute_built(self, execution: JobExecution, item: dict, ref: dict, step_key: str, build_id: str) -> JobOutcome:
        """Execute the plan a finished build produced, then wait for the execution."""
        build = await self.jobs.get(build_id, owner_key=item["owner_key"])
        if build["state"] != "succeeded":
            if build["state"] in TERMINAL_JOB_STATES | {"waiting_review"}:
                return self._review(recorded_error_code(build) or "ANALYSIS_REVIEW_REQUIRED")
            return self._wait(build_id)
        plan = await self.plans.get(build["result"]["plan_id"], owner_key=item["owner_key"])
        try:
            _, accepted = await self.commands.execute(
                execution.context,
                f"subscription-organize:{execution.claim.job_id}:{plan['plan_id']}",
                plan["plan_id"],
                expected_revision=plan["revision"],
                digest=plan["digest"],
                owner_key=item["owner_key"],
            )
        except MediaWorkflowError as exc:
            if exc.code in {"PLAN_STALE", "PLAN_CONFLICT", "ACTION_NOT_SUPPORTED"}:
                return self._review(exc.code)
            raise
        execute_id = accepted["job_id"]
        await self.jobs.checkpoint(
            execution.claim,
            step_key,
            {
                "state": "waiting",
                "analysis_ref": ref,
                "build_job_id": build_id,
                "execute_job_id": execute_id,
                "child_job_id": execute_id,
            },
        )
        return self._wait(execute_id)

    async def _unorganized_matches(self, item: dict, ref: dict, files: dict[EpisodeKey, dict]) -> list[dict] | JobOutcome:
        """Confirmed matches whose files are not organized yet; a review outcome when the analysis no longer describes the files."""
        by_id = {file["file_id"]: file for file in files.values()}
        binding_id = item["target"]["binding_id"]
        try:
            matches = await self.analyses.confirmed_matches(
                ref["analysis_id"],
                ref["revision"],
                binding_id=binding_id,
                file_ids=tuple(by_id),
            )
        except MediaWorkflowError as exc:
            if exc.code in {"PLAN_STALE", "NOT_FOUND", "ANALYSIS_REVIEW_REQUIRED"}:
                return self._review("ANALYSIS_REVIEW_REQUIRED")
            raise
        remaining = []
        for match in matches:
            target = match.get("organization_target") or {}
            final = by_id.get(target.get("file_id"))
            if final and all(final.get(field) == target.get(field) for field in ("parent_id", "name", "size", "sha1")):
                continue
            observed = by_id.get(match["file_id"])
            if not observed or (match["media_type"], match["tmdb_id"]) != (item["media_type"], item["tmdb_id"]):
                return self._review("ANALYSIS_REVIEW_REQUIRED")
            original = match["metadata"]
            if any(original.get(field) != observed.get(field) for field in ("binding_id", "parent_id", "name", "size", "sha1")):
                return self._review("ANALYSIS_REVIEW_REQUIRED")
            remaining.append(match)
        return remaining

    async def _build(self, execution: JobExecution, item: dict, ref: dict, step_key: str, remaining: list[dict]) -> JobOutcome:
        """Start a child job that builds the organize plan for ``remaining``, then wait for it."""
        selection = {"match_ids": [match["match_id"] for match in remaining]}
        async with self.plans.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            payload = {
                "plan_kind": "organize",
                "analysis_id": ref["analysis_id"],
                "analysis_revision": ref["revision"],
                "target_root_id": item["target"]["root_id"],
                "selection": selection,
                "naming": {},
                "rename": True,
                "operation_mode": "move",
            }
            child = await self.jobs.create_in(
                tx,
                JobCommand(
                    "plan.build",
                    ref["analysis_id"],
                    "subscription-plan:" + operation_digest({"job": job["job_id"], **payload}),
                    payload,
                    job["config_revision"],
                    item["owner_key"],
                    execution.context,
                    parent_job_id=job["job_id"],
                ),
            )
            await self.jobs.checkpoint_in(
                tx,
                execution.claim,
                step_key,
                {
                    "state": "waiting",
                    "analysis_ref": ref,
                    "build_job_id": child.job_id,
                    "child_job_id": child.job_id,
                },
            )
        return self._wait(child.job_id)

    def _wait(self, job_id: str) -> JobOutcome:
        return JobOutcome("waiting_external", {"dependency_job_ids": [job_id]}, self.jobs.clock() + _POLL_MS)

    @staticmethod
    def _review(code: str) -> JobOutcome:
        return JobOutcome("waiting_review", result={"outcome": "organization_review_required"}, code=code)
