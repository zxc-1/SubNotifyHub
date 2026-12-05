"""Complete a scan and submit its scheduled STRM follow-up after coverage is known."""

from dataclasses import replace

from application.usecases.media_workflows.strm import StrmCommands
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.scanner import Scanner


class ScanWorkflow:
    def __init__(self, scanner: Scanner, strm: StrmCommands):
        self.scanner = scanner
        self.strm = strm

    async def handle(self, execution: JobExecution) -> JobOutcome:
        outcome = await self.scanner.handle(execution)
        if outcome.state == "succeeded" and execution.job["input"].get("strm_followup"):
            child_id = await self.strm.follow_scan(execution, outcome.result["snapshot_id"])
            return replace(outcome, result={**outcome.result, "strm_job_id": child_id})
        return outcome
