"""Confirm previews and route accepted plans to explicitly installed executors."""

from collections.abc import Awaitable, Callable
from dataclasses import asdict

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import SqlTransaction
from services.media_workflows.jobs.recovery import control_outcome
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore, assert_plan_fresh, execution_key

type PlanHandler = Callable[[JobExecution, dict], Awaitable[JobOutcome | None]]


def _fresh(plan: dict, expected_revision: int, digest: str, now_ms: int) -> None:
    assert_plan_fresh(
        revision=plan["revision"],
        expected_revision=expected_revision,
        digest=plan["digest"],
        expected_digest=digest,
        expires_at_ms=plan["expires_at_ms"],
        now_ms=now_ms,
    )
    if plan["conflicts"]:
        raise MediaWorkflowError("PLAN_CONFLICT", "计划存在未处理的冲突")


class PlanDispatcher:
    def __init__(
        self,
        plans: PlanStore,
        *,
        strm: PlanHandler | None = None,
        organize: PlanHandler | None = None,
        share_receive: PlanHandler | None = None,
        strm_adopt: PlanHandler | None = None,
        strm_control: PlanHandler | None = None,
        organize_control: PlanHandler | None = None,
        share_receive_control: PlanHandler | None = None,
        strm_adopt_control: PlanHandler | None = None,
    ) -> None:
        self.plans = plans
        self._handlers = {
            "strm": strm,
            "strm_cleanup": strm,
            "organize": organize,
            "share_receive": share_receive,
            "strm_adopt": strm_adopt,
        }
        self._controls = {
            "strm": strm_control,
            "strm_cleanup": strm_control,
            "organize": organize_control,
            "share_receive": share_receive_control,
            "strm_adopt": strm_adopt_control,
        }

    def handler(self, plan_kind: str) -> PlanHandler:
        handler = self._handlers.get(plan_kind)
        if handler is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前不支持执行该类计划")
        return handler

    async def _execution_plan(self, tx: SqlTransaction, execution: JobExecution, *, for_dispatch: bool) -> dict:
        await execution.store.assert_fence(tx, execution.claim, for_dispatch=for_dispatch)
        plan = await self.plans.get_in(tx, execution.job["input"]["plan_id"], execution.job["context"]["owner_key"])
        if plan["execution_job_id"] != execution.claim.job_id:
            raise MediaWorkflowError("PLAN_NOT_READY", "计划尚不可执行")
        return plan

    async def execute(self, execution: JobExecution) -> JobOutcome | None:
        payload = execution.job["input"]
        async with self.plans.db.transaction() as tx:
            plan = await self._execution_plan(tx, execution, for_dispatch=True)
            if plan["state"] != "executing":
                raise MediaWorkflowError("PLAN_NOT_READY", "计划尚不可执行")
            _fresh(plan, payload["expected_revision"], payload["digest"], execution.store.clock())
            await self.plans.assert_sources_in(tx, plan)
        return await self.handler(plan["kind"])(execution, plan)

    async def control(self, execution: JobExecution) -> JobOutcome | None:
        async with self.plans.db.transaction() as tx:
            plan = await self._execution_plan(tx, execution, for_dispatch=False)
        handler = self._controls.get(plan["kind"])
        return await handler(execution, plan) if handler is not None else await control_outcome(execution)


class PlanCommands:
    def __init__(self, plans: PlanStore, jobs: JobStore, requests: IdempotencyStore, dispatcher: PlanDispatcher) -> None:
        self.plans = plans
        self.jobs = jobs
        self.requests = requests
        self.dispatcher = dispatcher

    async def execute(
        self,
        context: CommandContext,
        key: str,
        plan_id: str,
        *,
        expected_revision: int,
        digest: str,
        owner_key: str = LIBRARY_OWNER,
    ) -> tuple[int, dict]:
        payload = {"plan_id": plan_id, "expected_revision": expected_revision, "digest": digest}

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            plan = await self.plans.get_in(tx, plan_id, owner_key)
            _fresh(plan, expected_revision, digest, self.jobs.clock())
            if plan["state"] != "ready":
                raise MediaWorkflowError("PLAN_NOT_READY", "计划尚不可执行")
            self.dispatcher.handler(plan["kind"])
            await self.plans.assert_sources_in(tx, plan)
            job_input = {**payload, "mode": plan["kind"]}
            if (timeout := plan["inputs"].get("task_timeout_seconds")) is not None:
                job_input["task_timeout_seconds"] = timeout
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    kind="plan.execute",
                    subject_ref=plan_id,
                    dedupe_key=execution_key(plan_id),
                    payload=job_input,
                    config_revision=plan["config_revision"],
                    owner_key=owner_key,
                    context=context,
                    parent_job_id=plan["job_id"],
                ),
            )
            await self.plans.start_in(tx, plan_id)
            return 202, asdict(receipt)

        return await self.requests.execute(context.actor_key, "plans.execute", key, {**payload, "owner_key": owner_key}, command)
