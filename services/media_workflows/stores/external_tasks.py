"""Store and recover durable references to tasks owned by external engines."""

import json

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.stores.events import wall_time_ms


class ExternalTaskStore:
    def __init__(self, db: Db):
        self.db = db

    async def intent(self, operation_key: str) -> dict:
        row = await self.db.fetchone(
            """SELECT r.binding_id,r.intent_json,r.state,j.owner_key,j.cancel_requested_at_ms
               FROM mw_operation_receipts r JOIN mw_jobs j USING(job_id) WHERE r.operation_key=?""",
            (operation_key,),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "media transfer intent was not found")
        intent = json.loads(row["intent_json"])
        binding_id = intent.get("target_binding_id") or row["binding_id"]
        if not binding_id or not isinstance(intent.get("target_parent_id"), str) or not intent["target_parent_id"]:
            raise MediaWorkflowError("VALIDATION_ERROR", "media transfer has no verified target scope")
        return {
            **intent,
            "binding_id": binding_id,
            "state": row["state"],
            "owner_key": row["owner_key"],
            "cancel_requested": row["cancel_requested_at_ms"] is not None,
        }

    async def binding(self, binding_id: str) -> dict:
        row = await self.db.fetchone("SELECT principal_digest,credential_ref,state FROM mw_bindings WHERE binding_id=?", (binding_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "media target binding was not found")
        return dict(row)

    async def get(self, operation_key: str) -> dict | None:
        row = await self.db.fetchone("SELECT * FROM mw_external_tasks WHERE operation_key=?", (operation_key,))
        if row is None:
            return None
        item = dict(row)
        item["receipt"] = json.loads(item.pop("receipt_json")) if item["receipt_json"] else None
        return item

    async def observe(
        self,
        operation_key: str,
        external_task_id: str,
        *,
        state: str,
        receipt: dict,
        engine: str = "rapid",
    ) -> None:
        async with self.db.transaction() as tx:
            existing = await tx.fetchone("SELECT engine,external_task_id FROM mw_external_tasks WHERE operation_key=?", (operation_key,))
            owner = await tx.fetchone("SELECT operation_key FROM mw_external_tasks WHERE engine=? AND external_task_id=?", (engine, external_task_id))
            if (existing and tuple(existing) != (engine, external_task_id)) or (owner and owner[0] != operation_key):
                raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "media operation already references a different external task")
            await tx.execute(
                """INSERT INTO mw_external_tasks(operation_key,engine,external_task_id,state,observed_at_ms,receipt_json)
                   VALUES (?,?,?,?,?,?) ON CONFLICT(operation_key) DO UPDATE SET state=excluded.state,
                   observed_at_ms=excluded.observed_at_ms,receipt_json=excluded.receipt_json""",
                (operation_key, engine, external_task_id, state, wall_time_ms(), json.dumps(receipt, ensure_ascii=False)),
            )
