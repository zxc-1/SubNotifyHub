"""Dispatch immutable preview requests by their persisted plan kind."""

from collections.abc import Mapping

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.jobs.registry import JobExecution, JobHandler, JobOutcome


class PlanBuilders:
    def __init__(self, builders: Mapping[str, JobHandler]):
        self.builders = dict(builders)

    async def handle(self, execution: JobExecution) -> JobOutcome | None:
        kind = execution.job["input"].get("plan_kind", "strm")
        if kind not in self.builders:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "未注册这类预览计划")
        return await self.builders[kind](execution)
