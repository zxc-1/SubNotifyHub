"""Persist subscription scan and analysis dependencies before acquisition or organization."""

from dataclasses import asdict

from application.usecases.media_workflows.subscription_scan_scope import subscription_scan_filter
from domain.media_workflows.models import JobCommand
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.job_errors import recorded_error_code
from services.media_workflows.subscriptions.checkpoints import subscription_step_key


def _scan_context(saved, metadata, query, *, phase, files) -> dict:
    """What the library scan and analysis must know about this subscription and its verified files."""
    known = {}
    for episode, file in (files or {}).items():
        known.setdefault(
            file["file_id"],
            {key: file.get(key) for key in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "modified_at_ms", "quality")} | {"episodes": []},
        )["episodes"].append(asdict(episode))
    saved = {**saved, "verified_files": list(known.values())}
    # An already confirmed absolute delivery cannot be found by scanning the original base.
    if phase == "inventory_library":
        saved["absolute_ids"] = [file["file_id"] for file in (files or {}).values() if file.get("classified_path")]
    saved["subscription_context"] = {
        "query": asdict(query),
        "canonical": metadata["canonical"],
        "episodes": [row["episode"] for row in metadata["episodes"]],
        "verified_files": saved["verified_files"],
    }
    return saved


class SubscriptionLibrary:
    def __init__(self, db, jobs, drive):
        self.db, self.jobs, self.drive = db, jobs, drive
        self.analyses = AnalysisStore(db, jobs)

    async def prepare(self, execution, item, metadata, query, *, phase, files=None):
        key = subscription_step_key(phase, execution.claim.attempt_no, execution.job["input"])
        steps = {row["key"]: row["checkpoint"] for row in execution.job["steps"]}
        saved = steps.get(key, {})
        if saved.get("state") == "confirmed":
            return saved["analysis_ref"]
        if not saved.get("scan_job_id"):
            saved = _scan_context(saved, metadata, query, phase=phase, files=files)
            target = item["target"]
            scan = {"binding_id": target["binding_id"], "root_id": target["root_id"], "recursive": True}
            if await self._read_whole_target_before(item):
                organization = OrganizationConfig.model_validate(execution.job["config_snapshot"].get("organization", {}))
                selection = await subscription_scan_filter(self.drive, item, metadata, query, organization, files)
                scan = {**scan, "recursive": False, "filters": selection.as_filters()}
            return await self._child(execution, item, key, saved, "library.scan", "scan_job_id", scan)
        scan = await self.jobs.get(saved["scan_job_id"], owner_key=item["owner_key"])
        if scan["state"] != "succeeded":
            return self._dependency(scan)
        if not saved.get("analysis_job_id"):
            payload = {
                "snapshot_id": scan["result"]["snapshot_id"],
                "mode": "tmdb",
                "subscription_context": saved["subscription_context"],
            }
            return await self._child(execution, item, key, saved, "library.analyze", "analysis_job_id", payload)
        analysis_job = await self.jobs.get(saved["analysis_job_id"], owner_key=item["owner_key"])
        if analysis_job["state"] != "succeeded":
            return self._dependency(analysis_job)
        analysis_id = analysis_job["result"]["analysis_id"]
        analysis = await self.analyses.get(analysis_id)
        if await self._needs_review(execution, analysis_id, analysis, saved, phase=phase, files=files):
            return JobOutcome("waiting_review", {"analysis_id": analysis_id}, code="ANALYSIS_REVIEW_REQUIRED")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            await self.analyses.confirm_in(tx, analysis_id, analysis["revision"])
            ref = {"analysis_id": analysis_id, "revision": analysis["revision"]}
            await self.jobs.checkpoint_in(tx, execution.claim, key, {**saved, "state": "confirmed", "analysis_ref": ref})
        return ref

    async def _read_whole_target_before(self, item) -> bool:
        """Whether a round of this subscription already confirmed an inventory scan of the same target.

        The first such round always reads the whole target, so the files of the work found anywhere below it are indexed;
        later rounds only read the folders that hold them, the organization folders and folders named after the work.
        """
        target = item["target"]
        row = await self.db.fetchone(
            """SELECT 1 FROM mw_jobs j JOIN mw_job_steps s ON s.job_id=j.job_id
               WHERE j.owner_key=? AND j.kind='subscription.run' AND j.subject_ref=?
                 AND json_extract(j.input_json,'$.subscription.target.binding_id')=?
                 AND json_extract(j.input_json,'$.subscription.target.root_id')=?
                 AND s.step_key GLOB 'inventory_library.*' AND s.state='confirmed'
               ORDER BY j.created_at_ms DESC LIMIT 1""",
            (item["owner_key"], item["subscription_id"], target["binding_id"], target["root_id"]),
        )
        return row is not None

    async def _needs_review(self, execution, analysis_id, analysis, saved, *, phase, files) -> bool:
        """Whether a person must look at the analysis before the run can trust it."""
        inventory_ref = execution.job["input"].get("inventory_analysis_ref") or {}
        if phase == "inventory_library" and inventory_ref.get("analysis_id") == analysis_id and inventory_ref["revision"] != analysis["revision"]:
            return True
        if files and {row["file_id"] for row in files.values()} - await self._covered_files(analysis_id, saved):
            return True
        return phase == "inventory_library" and bool(analysis["summary"]["review"])

    async def _covered_files(self, analysis_id, saved) -> set:
        page = await self.analyses.list_files(analysis_id, limit=200)
        covered = set()
        while True:
            covered.update(row["file_id"] for row in page["items"] if row["decision"] in {"auto", "manual"})
            if not page["next_cursor"]:
                break
            page = await self.analyses.list_files(analysis_id, cursor=page["next_cursor"], limit=200)
        covered.update(saved.get("absolute_ids", []))
        return covered

    @staticmethod
    def dependencies(execution):
        return [
            step["checkpoint"]["child_job_id"]
            for step in execution.job["steps"]
            if step["key"].startswith(("inventory_library.", "delivery_library."))
            and step["checkpoint"].get("child_job_id")
            and step["checkpoint"].get("state") != "confirmed"
        ]

    async def cancel_pending(self, execution):
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim)
            for child_id in self.dependencies(execution):
                row = await tx.fetchone(
                    "SELECT state,revision FROM mw_jobs WHERE job_id=? AND parent_job_id=? AND kind IN ('library.scan','library.analyze')",
                    (child_id, execution.claim.job_id),
                )
                if row and row["state"] not in TERMINAL_JOB_STATES:
                    await self.jobs.cancel_in(tx, child_id, row["revision"], context=execution.context)

    async def _child(self, execution, item, key, saved, kind, field, payload):
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            child = await self.jobs.create_in(
                tx,
                JobCommand(
                    kind,
                    item["target"]["root_id"],
                    f"subscription-library:{job['job_id']}:{key}:{kind}",
                    payload,
                    job["config_revision"],
                    item["owner_key"],
                    execution.context,
                    parent_job_id=job["job_id"],
                ),
            )
            await self.jobs.checkpoint_in(tx, execution.claim, key, {**saved, "state": "waiting", field: child.job_id, "child_job_id": child.job_id})
        return JobOutcome("waiting_external", {"dependency_job_ids": [child.job_id]}, self.jobs.clock() + 5000)

    def _dependency(self, job):
        if job["state"] in TERMINAL_JOB_STATES | {"waiting_review"}:
            code = recorded_error_code(job) or "SCAN_INCOMPLETE"
            return JobOutcome("waiting_review", {"dependency_job_ids": [job["job_id"]]}, code=code)
        return JobOutcome("waiting_external", {"dependency_job_ids": [job["job_id"]]}, self.jobs.clock() + 5000)
