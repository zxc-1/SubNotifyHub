"""Durable intent before dispatch and independently verifiable operation outcomes."""

import json
import time

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobClaim
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.jobs import JobStore


def _json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class ReceiptStore:
    def __init__(self, db: Db, jobs: JobStore, events: EventStore | None = None):
        self.db = db
        self.jobs = jobs
        self.events = events if events is not None else EventStore(db)

    async def prepare_in(self, tx: SqlTransaction, operation_key: str, job_id: str, step_key: str, kind: str, intent: dict, request_digest: str) -> str:
        data = _json(intent)
        old = await tx.fetchone("SELECT * FROM mw_operation_receipts WHERE operation_key=?", (operation_key,))
        if old:
            expected = (job_id, step_key, kind, data, request_digest)
            if tuple(old[k] for k in ("job_id", "step_key", "kind", "intent_json", "request_digest")) != expected:
                raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "操作键与原始意图不匹配")
            return old["state"]
        await tx.execute(
            """INSERT INTO mw_operation_receipts(operation_key,job_id,step_key,kind,binding_id,state,request_digest,intent_json,updated_at_ms)
               VALUES (?,?,?,?,?,'prepared',?,?,?)""",
            (
                operation_key,
                job_id,
                step_key,
                kind,
                intent.get("binding_id") or intent.get("target_binding_id"),
                request_digest,
                data,
                time.time_ns() // 1_000_000,
            ),
        )
        return "prepared"

    async def get(self, operation_key: str) -> dict | None:
        row = await self.db.fetchone("SELECT * FROM mw_operation_receipts WHERE operation_key=?", (operation_key,))
        if row is None:
            return None
        result = dict(row)
        result["intent"] = json.loads(result.pop("intent_json"))
        receipt = result.pop("receipt_json")
        result["receipt"] = json.loads(receipt) if receipt is not None else None
        return result

    async def mark_dispatched(self, claim: JobClaim, operation_key: str) -> None:
        await self._transition(claim, operation_key, "dispatched", {"prepared"})

    async def confirm(self, claim: JobClaim, operation_key: str, receipt: dict) -> None:
        await self._transition(claim, operation_key, "confirmed", {"dispatched", "unknown"}, receipt=receipt)

    async def mark_unknown(self, claim: JobClaim, operation_key: str, error_code: str) -> None:
        await self._transition(claim, operation_key, "unknown", {"dispatched", "unknown"}, receipt={"error_code": error_code}, code=error_code)

    async def reject(self, claim: JobClaim, operation_key: str, error_code: str, *, details: dict | None = None) -> None:
        receipt = {**(details or {}), "error_code": error_code}
        await self._transition(claim, operation_key, "rejected", {"prepared", "dispatched"}, receipt=receipt, code=error_code)

    async def _transition(
        self,
        claim: JobClaim,
        key: str,
        state: str,
        allowed: set[str],
        *,
        receipt: dict | None = None,
        code: str | None = None,
    ) -> None:
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=state == "dispatched")
            row = await tx.fetchone("SELECT state,step_key,receipt_json FROM mw_operation_receipts WHERE operation_key=? AND job_id=?", (key, claim.job_id))
            if row is None:
                raise MediaWorkflowError("NOT_FOUND", "没有找到任务的操作意图")
            encoded = _json(receipt) if receipt is not None else None
            if state in {"confirmed", "unknown", "rejected"} and row["state"] == state and row["receipt_json"] == encoded:
                return
            if row["state"] not in allowed:
                raise MediaWorkflowError("INVALID_STATE", "操作已派发或结束，请根据原始回执核验")
            now = time.time_ns() // 1_000_000
            await tx.execute("UPDATE mw_operation_receipts SET state=?,receipt_json=?,updated_at_ms=? WHERE operation_key=?", (state, encoded, now, key))
            context = CommandContext(
                **{k: job[k] for k in ("actor_key", "origin", "trace_id", "request_id", "backend_instance_id", "parent_trace_id", "parent_span_id")}
            )
            await self.events.append_in(
                tx,
                "operation.updated",
                context=context,
                owner_key=job["owner_key"],
                job_id=claim.job_id,
                attempt_no=claim.attempt_no,
                step_key=row["step_key"],
                operation_key=key,
                level="WARNING" if code else "INFO",
                payload={"state": state},
                code=code,
                now_ms=now,
            )
