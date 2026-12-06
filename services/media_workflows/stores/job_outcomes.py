"""Jobs held on operations whose outcome nobody has confirmed yet: when they look again, and how a review settles them.

``JobOutcomeReviews`` is mixed into ``JobStore``, whose rows, revisions, state changes and events its commands use.
"""

import json
from collections.abc import Collection
from sqlite3 import Row

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobReceipt
from services.media_workflows.db import SqlTransaction
from services.media_workflows.stores.events import clean_event_text
from services.media_workflows.stores.job_errors import default_message

OUTCOME_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
NOT_APPLIED = "MANUALLY_NOT_APPLIED"
_OUTCOME_WAIT_STATES = frozenset({"reconciling", "waiting_review"})
# A job held on an unknown outcome checks again no sooner than the outcome has been unknown, from a minute up to an hour.
_FIRST_CHECK_MS = 60_000
_LONGEST_CHECK_MS = 3_600_000
# A parent held on a review of work it did not start has no receipt to date its wait from.
_NO_RECEIPT_CHECK_MS = 600_000


def _media_error(code: str, message: str | None = None) -> MediaWorkflowError:
    return MediaWorkflowError(code, message or default_message(code))


def _receipt(row: Row) -> JobReceipt:
    return JobReceipt(row["job_id"], row["state"], row["attempt_no"], row["revision"], False)


def due_review_clause(external_kinds: Collection[str] | None) -> tuple[str, tuple[str, ...]]:
    """The control-claim condition, with its parameters, for reviews of kinds with a control handler whose outcome check is due."""
    if not external_kinds:
        return "", ()
    marks = ",".join("?" for _ in external_kinds)
    return f" OR j.state='waiting_review' AND j.error_code=? AND j.kind IN ({marks})", (OUTCOME_UNKNOWN, *external_kinds)


async def _unknown_since(tx: SqlTransaction, job_id: str) -> int | None:
    """Since when the oldest unsettled operation of the job or of a job it started has been waiting for its outcome."""
    row = await tx.fetchone(
        """WITH RECURSIVE family(job_id) AS (
               SELECT ? UNION SELECT child.job_id FROM mw_jobs child JOIN family f ON child.parent_job_id=f.job_id
           ) SELECT min(r.updated_at_ms) FROM mw_operation_receipts r JOIN family USING(job_id) WHERE r.state IN ('dispatched','unknown')""",
        (job_id,),
    )
    return row[0]


async def outcome_check_at_in(tx: SqlTransaction, row: Row, next_state: str, code: str | None, requested: int | None, now: int) -> int | None:
    """When a job waiting on an unknown outcome looks again: no sooner than the outcome has been unknown, at least
    a minute and at most an hour later. Until then a reconciling job keeps the poll its handler asked for."""
    if next_state == "waiting_review" and (code or row["error_code"]) == OUTCOME_UNKNOWN:
        since = await _unknown_since(tx, row["job_id"])
        wait = _NO_RECEIPT_CHECK_MS if since is None else min(_LONGEST_CHECK_MS, max(_FIRST_CHECK_MS, now - since))
        return max(requested or now, now + wait)
    if next_state == "reconciling":
        since = await _unknown_since(tx, row["job_id"])
        if since is not None and now - since >= _FIRST_CHECK_MS:
            return max(requested or now, now + min(_LONGEST_CHECK_MS, now - since))
    return requested


async def _wake_parent_in(tx: SqlTransaction, parent_id: str, now: int) -> None:
    """A parent held for review on this job's unknown outcome looks again right away instead of at its next check."""
    await tx.execute(
        "UPDATE mw_jobs SET available_at_ms=? WHERE job_id=? AND state='waiting_review' AND error_code=? AND available_at_ms>?",
        (now, parent_id, OUTCOME_UNKNOWN, now),
    )


async def wake_parent_after_in(tx: SqlTransaction, row: Row, next_state: str, now: int) -> None:
    """The job stops waiting on an outcome, so a parent held on it need not wait for its own next check."""
    if row["state"] in _OUTCOME_WAIT_STATES and next_state not in _OUTCOME_WAIT_STATES and row["parent_job_id"]:
        await _wake_parent_in(tx, row["parent_job_id"], now)


def _awaits_outcome_check(row: Row, unknown_operations: int) -> bool:
    """The job waits, unleased, on an outcome it or a job it started has not confirmed yet."""
    waiting = row["state"] in _OUTCOME_WAIT_STATES and row["lease_owner"] is None
    return waiting and (unknown_operations > 0 or row["error_code"] == OUTCOME_UNKNOWN)


async def _has_open_child(tx: SqlTransaction, job_id: str) -> bool:
    child = await tx.fetchone(
        "SELECT 1 FROM mw_jobs WHERE parent_job_id=? AND state NOT IN ('succeeded','partial_success','failed','cancelled') LIMIT 1", (job_id,)
    )
    return child is not None


async def _unknown_operations_in(tx: SqlTransaction, job_id: str) -> list[Row]:
    return await tx.fetchall(
        "SELECT operation_key,step_key FROM mw_operation_receipts WHERE job_id=? AND state IN ('dispatched','unknown') ORDER BY operation_key", (job_id,)
    )


async def review_actions_in(tx: SqlTransaction, row: Row, unknown_operations: int) -> dict[str, bool]:
    """The recheck and mark_not_applied actions a job view offers."""
    checkable = _awaits_outcome_check(row, unknown_operations)
    settle = checkable and unknown_operations > 0 and not await _has_open_child(tx, row["job_id"])
    return {"recheck": checkable, "mark_not_applied": settle}


class JobOutcomeReviews:
    """Review commands of ``JobStore``: reopen a review for its control handler, check unknown outcomes now, record an
    administrator's verdict, or complete a review from verified evidence."""

    async def _reopen_review(self, tx: SqlTransaction, row: Row, now: int) -> Row:
        """Hand a review back to its control handler: an STRM task past its time budget, or an unknown outcome due for a check."""
        attempt = await self._attempt(tx, row)
        started = attempt["started_at_ms"]
        if row["kind"] == "strm.task" and started is not None and started + attempt["timeout_seconds"] * 1000 <= now:
            return await self._change_state(tx, row, "reconciling", now, code="TASK_TIMEOUT")
        return await self._change_state(tx, row, "reconciling", now, fields={"message": "自动重新核对结果不明的操作"})

    async def recheck(self, job_id: str, expected_revision: int, *, context: CommandContext | None = None, owner_key: str | None = None) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.recheck_in(tx, job_id, expected_revision, context=context, owner_key=owner_key)

    async def recheck_in(
        self, tx: SqlTransaction, job_id: str, expected_revision: int, *, context: CommandContext | None = None, owner_key: str | None = None
    ) -> JobReceipt:
        """Check the unknown outcomes now instead of at the next automatic check."""
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if not _awaits_outcome_check(row, len(await _unknown_operations_in(tx, job_id))):
            raise _media_error("INVALID_STATE", "这个任务现在没有等核对的操作")
        now = self.clock()
        fields = {"message": "已安排立即重新核对结果不明的操作"}
        return _receipt(await self._change_state(tx, row, "reconciling", now, available_at_ms=now, context=context, fields=fields))

    async def mark_not_applied(
        self, job_id: str, expected_revision: int, reason: str, *, context: CommandContext | None = None, owner_key: str | None = None
    ) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.mark_not_applied_in(tx, job_id, expected_revision, reason, context=context, owner_key=owner_key)

    async def mark_not_applied_in(
        self, tx: SqlTransaction, job_id: str, expected_revision: int, reason: str, *, context: CommandContext | None = None, owner_key: str | None = None
    ) -> JobReceipt:
        """Record what an administrator verified: the job's unknown operations did not take effect. The job then ends,
        its paths are free again, and later runs read the cloud state afresh."""
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if not isinstance(reason, str) or not reason.strip():
            raise _media_error("VALIDATION_ERROR", "请写明核实的情况")
        operations = await _unknown_operations_in(tx, job_id)
        if not operations or not _awaits_outcome_check(row, len(operations)):
            raise _media_error("INVALID_STATE", "这个任务现在没有等核对的操作")
        if await _has_open_child(tx, job_id):
            raise _media_error("INVALID_STATE", "还有没结束的子任务，请先处理子任务")
        now, reason = self.clock(), clean_event_text(reason.strip())
        attribution = context if context is not None else await self._trigger(tx, row)
        resolution = json.dumps({"error_code": NOT_APPLIED, "resolved_by": attribution.actor_key, "reason": reason}, ensure_ascii=False)
        for operation in operations:
            await tx.execute(
                "UPDATE mw_operation_receipts SET state='rejected',receipt_json=?,updated_at_ms=? WHERE operation_key=?", (resolution, now, operation[0])
            )
            # The organization plan shows the same verdict on its action.
            await tx.execute(
                "UPDATE mw_plan_actions SET state='failed',error_code=? WHERE operation_key=? AND state IN ('dispatched','unknown')",
                (NOT_APPLIED, operation[0]),
            )
            await self.events.append_in(
                tx,
                "operation.updated",
                context=attribution,
                owner_key=row["owner_key"],
                job_id=job_id,
                attempt_no=row["attempt_no"],
                step_key=operation[1],
                operation_key=operation[0],
                level="WARNING",
                code=NOT_APPLIED,
                payload={"state": "rejected", "outcome": "not_applied", "message": reason},
                now_ms=now,
            )
        updated = await self._change_state(tx, row, "cancelled", now, code=NOT_APPLIED, context=context, fields={"message": reason})
        if row["parent_job_id"]:
            await _wake_parent_in(tx, row["parent_job_id"], now)
        return _receipt(updated)

    async def finish_review_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        state: str,
        result: dict,
        *,
        context: CommandContext,
        owner_key: str,
        code: str | None = None,
    ) -> JobReceipt:
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if row["state"] != "waiting_review" or row["lease_owner"] is not None or state not in {"succeeded", "failed"}:
            raise _media_error("INVALID_STATE", "Only an unleased review can be completed from verified evidence")
        if await self._has_unresolved(tx, job_id):
            raise _media_error("OPERATION_OUTCOME_UNKNOWN")
        if row["cancel_requested_at_ms"] is not None:
            state = "cancelled"
        updated = await self._change_state(tx, row, state, self.clock(), result=result, code=code, context=context)
        return _receipt(updated)
