"""Run one durable job with independent lease and execution-budget supervision."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobClaim
from services.media_workflows.cloud_pacing import pacing_scope
from services.media_workflows.config import Pan115Config
from services.media_workflows.jobs.recovery import control_outcome, read_error_outcome
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.stores.jobs import JobStore

_LOG = logging.getLogger(__name__)
type BindContext = Callable[..., AbstractContextManager[object]]


class JobRunner:
    def __init__(
        self,
        jobs: JobStore,
        registry: JobRegistry,
        *,
        worker_id: str,
        lease_ms: int,
        heartbeat_ms: int,
        clock: Callable[[], int] | None = None,
        bind: BindContext | None = None,
        max_execution: int = 1,
    ) -> None:
        if not worker_id or not 0 < heartbeat_ms < lease_ms or max_execution < 1:
            raise ValueError("Expected a worker ID, heartbeat shorter than lease, and positive execution concurrency")
        self._jobs = jobs
        self._registry = registry
        self._worker_id = worker_id
        self._lease_ms = lease_ms
        self._heartbeat_ms = heartbeat_ms
        self._clock = clock or jobs.clock
        self._bind = bind
        self._max_execution = max_execution
        self._active_execution = 0
        self._active_control = 0
        self._stopped = False
        self._cleanup: set[asyncio.Task[None]] = set()

    @property
    def max_execution(self) -> int:
        """Jobs this runner executes at the same time; control work has a slot of its own besides these."""
        return self._max_execution

    def configure(self, *, max_execution: int, lease_ms: int, heartbeat_ms: int) -> None:
        if max_execution < 1 or not 0 < heartbeat_ms < lease_ms:
            raise ValueError("Invalid worker concurrency or heartbeat")
        self._max_execution = max_execution
        self._lease_ms = lease_ms
        self._heartbeat_ms = heartbeat_ms

    async def run_once(self, now_ms: int | None = None) -> bool:
        if self._stopped:
            return False
        now = self._clock() if now_ms is None else now_ms
        try:
            recovered = await self._jobs.recover_expired(now)
            if not self._active_control and not self._stopped:
                if await self._claim_slot(now, control=True):
                    return True
            if self._active_execution < self._max_execution and not self._stopped:
                if await self._claim_slot(now, control=False):
                    return True
        except MediaWorkflowError as exc:
            if exc.code != "MEDIA_DB_BUSY":
                raise
            _LOG.info("Media job poll deferred while SQLite is busy", extra={"code": exc.code})
            return False
        return bool(recovered)

    async def _claim_slot(self, now: int, *, control: bool) -> bool:
        if control:
            self._active_control += 1
        else:
            self._active_execution += 1
        lease_ms, heartbeat_ms = self._lease_ms, self._heartbeat_ms
        claim = None
        task = None
        try:
            if control:
                claim = await self._jobs.claim_control(
                    self._worker_id,
                    now,
                    lease_ms,
                    track_local=True,
                    external_kinds=self._registry.control_kinds,
                )
            else:
                claim = await self._jobs.claim(self._worker_id, now, lease_ms, track_local=True)
            if claim is None:
                return False
            if self._stopped:
                return False
            job = await self._jobs.execution_details(claim)
            if not control and job["state"] != "running":
                return True
            attempt = job["attempts"][-1]
            trigger = CommandContext(**attempt["trigger_context"])
            context = replace(trigger, trace_id=job["context"]["trace_id"])
            execution = JobExecution(claim, job, self._jobs, context, attempt["span_id"])
            budget = None
            if not control:
                budget = attempt["active_since_ms"] + attempt["timeout_seconds"] * 1000 - attempt["active_elapsed_ms"]
                if self._clock() >= budget:
                    await self._jobs.timeout(claim, self._clock())
                    return True
            task = asyncio.create_task(self._invoke(execution, control=control))
            await self._supervise(execution, task, budget=budget, lease_ms=lease_ms, heartbeat_ms=heartbeat_ms)
            return True
        except MediaWorkflowError as exc:
            if not await self._absorb_claim_error(exc, claim):
                raise
            return True
        finally:
            await self._finish_slot(claim, task, control)

    async def _absorb_claim_error(self, exc: MediaWorkflowError, claim: JobClaim | None) -> bool:
        """Return True when a claim-time error is settled here; False tells the caller to re-raise it."""
        if exc.code == "TASK_TIMEOUT" and claim is not None:
            try:
                await self._jobs.timeout(claim, self._clock())
            except MediaWorkflowError as timeout_error:
                if timeout_error.code != "LEASE_LOST":
                    raise
            return True
        return exc.code == "LEASE_LOST"

    async def _finish_slot(self, claim: JobClaim | None, task: asyncio.Task[JobOutcome] | None, control: bool) -> None:
        if claim is None:
            self._release_slot(control)
        elif task is not None and not task.done():
            task.cancel()
            cleanup = asyncio.create_task(self._wait_then_release(task, claim, control))
            self._cleanup.add(cleanup)
            cleanup.add_done_callback(self._observe_cleanup)
        else:
            if task is not None and not task.cancelled():
                task.exception()
            await self._release(claim, control)

    async def _invoke(self, execution: JobExecution, *, control: bool) -> JobOutcome:
        binder = (
            self._bind(execution.context, job_id=execution.claim.job_id, attempt_no=execution.claim.attempt_no, span_id=execution.span_id)
            if self._bind is not None
            else nullcontext()
        )
        with binder, pacing_scope(Pan115Config.model_validate(execution.job["config_snapshot"].get("pan115", {}))):
            handler = self._registry.handler(execution.job["kind"], control=control)
            if handler is None:
                if control:
                    return await control_outcome(execution)
                return JobOutcome("failed", code="JOB_HANDLER_UNAVAILABLE")
            try:
                result = await handler(execution)
                if isinstance(result, JobOutcome):
                    return result
                if result is not None:
                    raise TypeError("Job handlers return a JobOutcome or None")
                if control:
                    return JobOutcome(execution.job["state"], available_at_ms=self._clock() + self._heartbeat_ms)
                return JobOutcome("succeeded")
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
                if control:
                    return JobOutcome(execution.job["state"], available_at_ms=self._clock() + self._heartbeat_ms, code=exc.code, message=exc.message)
                return read_error_outcome(execution, exc)
            except Exception:
                if control:
                    return JobOutcome(
                        execution.job["state"],
                        available_at_ms=self._clock() + self._heartbeat_ms,
                        code="JOB_HANDLER_FAILED",
                    )
                return JobOutcome("failed", code="JOB_HANDLER_FAILED")

    async def _supervise(
        self,
        execution: JobExecution,
        task: asyncio.Task[JobOutcome],
        *,
        budget: int | None,
        lease_ms: int,
        heartbeat_ms: int,
    ) -> None:
        loop = asyncio.get_running_loop()
        heartbeat_seconds = heartbeat_ms / 1000
        beat_at = loop.time() + heartbeat_seconds
        claim, state = execution.claim, execution.job["state"]
        # Control tasks also have a bound, independent of regular attempt time accounting.
        control_deadline = loop.time() + lease_ms / 1000 if budget is None else None
        while True:
            now = self._clock()
            elapsed = loop.time()
            if budget is not None and now >= budget:
                await self._jobs.timeout(claim, now)
                return
            if control_deadline is not None and elapsed >= control_deadline:
                await self._jobs.transition(
                    claim,
                    state,
                    available_at_ms=now + self._heartbeat_ms,
                    expected_state=state,
                    code="CONTROL_TIMEOUT",
                )
                return
            if task.done():
                outcome = task.result()
                try:
                    await self._jobs.transition(
                        claim,
                        outcome.state,
                        outcome.result,
                        outcome.available_at_ms,
                        expected_state=state,
                        code=outcome.code,
                        new_attempt=outcome.new_attempt,
                        message=outcome.message,
                    )
                except MediaWorkflowError as exc:
                    if exc.code == "TASK_TIMEOUT" and state != "running":
                        await self._jobs.transition(claim, "failed", outcome.result, expected_state=state, code=exc.code)
                    elif exc.code == "OPERATION_OUTCOME_UNKNOWN":
                        fallback = "waiting_review" if state == "reconciling" else "reconciling"
                        await self._jobs.transition(
                            claim,
                            fallback,
                            outcome.result,
                            expected_state=state,
                            code=outcome.code or exc.code,
                        )
                    else:
                        raise
                return
            if elapsed >= beat_at:
                await self._jobs.heartbeat(claim, now, lease_ms, expected_state=state)
                beat_at = loop.time() + heartbeat_seconds
            wait_for = beat_at - loop.time()
            if budget is not None:
                wait_for = min(wait_for, (budget - now) / 1000)
            elif control_deadline is not None:
                wait_for = min(wait_for, control_deadline - loop.time())
            await asyncio.wait({task}, timeout=max(wait_for, 0))

    def _release_slot(self, control: bool) -> None:
        if control:
            self._active_control -= 1
        else:
            self._active_execution -= 1

    async def _release(self, claim: JobClaim, control: bool) -> None:
        try:
            await self._jobs.release_after_stop(claim)
        finally:
            self._jobs.untrack(claim)
            self._release_slot(control)

    async def _wait_then_release(self, task: asyncio.Task[JobOutcome], claim: JobClaim, control: bool) -> None:
        try:
            await asyncio.gather(task, return_exceptions=True)
        finally:
            await self._release(claim, control)

    def _observe_cleanup(self, cleanup: asyncio.Task[None]) -> None:
        self._cleanup.discard(cleanup)
        if not cleanup.cancelled() and cleanup.exception() is not None:
            _LOG.error("Media job cleanup failed", extra={"error_type": type(cleanup.exception()).__name__})

    async def wait_idle(self) -> None:
        """Wait for detached handlers after their supervising run_once calls have stopped."""
        if self._cleanup:
            await asyncio.shield(asyncio.gather(*self._cleanup, return_exceptions=True))

    def stop_claiming(self) -> None:
        self._stopped = True
