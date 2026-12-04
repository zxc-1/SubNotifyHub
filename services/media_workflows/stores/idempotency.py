"""HTTP command deduplication in the same transaction as the command's writes."""

import hmac
import json
import time
from collections.abc import Awaitable, Callable, Iterable

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db, SqlTransaction

CommandHandler = Callable[[SqlTransaction], Awaitable[tuple[int, dict]]]
PreviousInputs = Callable[[dict], Iterable[dict]]


class IdempotencyStore:
    def __init__(self, db: Db, vault: MediaSecretVault):
        self.db = db
        self.vault = vault

    def _key(self, actor_key: str, operation: str, request_key: str) -> tuple[str, str, str]:
        if not actor_key or not operation or not request_key.strip() or len(request_key) > 256:
            raise MediaWorkflowError("VALIDATION_ERROR", "命令必须包含有效的 Idempotency-Key")
        return actor_key, operation, request_key

    def _digest(self, request: dict) -> str:
        body = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        return self.vault.request_hmac(body.encode("utf-8"))

    async def _previous(self, tx, row, digest, previous_inputs: PreviousInputs | None = None) -> tuple[int, dict]:
        response = json.loads(row["response_json"]) if row["state"] == "completed" else None
        if not hmac.compare_digest(row["request_digest"], digest):
            if (
                response is None
                or previous_inputs is None
                or not any(hmac.compare_digest(row["request_digest"], self._digest(body)) for body in previous_inputs(response))
            ):
                raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "该请求键已用于不同的命令")
        if response is not None:
            return row["response_status"], response
        details = {}
        if row["job_id"]:
            job = await tx.fetchone("SELECT job_id,state,revision FROM mw_jobs WHERE job_id=?", (row["job_id"],))
            if job:
                details["job"] = dict(job)
                receipts = await tx.fetchall("SELECT operation_key,state FROM mw_operation_receipts WHERE job_id=?", (row["job_id"],))
                details["operations"] = [dict(receipt) for receipt in receipts]
        raise MediaWorkflowError("IDEMPOTENCY_IN_PROGRESS", "该请求已受理，等待原始命令的回执", details=details)

    async def replay(
        self, actor_key: str, operation: str, request_key: str, request: dict, *, previous_inputs: PreviousInputs | None = None
    ) -> tuple[int, dict] | None:
        key = self._key(actor_key, operation, request_key)
        async with self.db.transaction() as tx:
            row = await tx.fetchone("SELECT * FROM mw_idempotency WHERE actor_key=? AND operation=? AND request_key=?", key)
            return None if row is None else await self._previous(tx, row, self._digest(request), previous_inputs)

    async def execute(self, actor_key: str, operation: str, request_key: str, normalized_request: dict, command_handler: CommandHandler) -> tuple[int, dict]:
        async with self.db.transaction() as tx:
            return await self.execute_in(tx, actor_key, operation, request_key, normalized_request, command_handler)

    async def execute_in(
        self, tx: SqlTransaction, actor_key: str, operation: str, request_key: str, normalized_request: dict, command_handler: CommandHandler
    ) -> tuple[int, dict]:
        key = self._key(actor_key, operation, request_key)
        digest = self._digest(normalized_request)
        row = await tx.fetchone("SELECT * FROM mw_idempotency WHERE actor_key=? AND operation=? AND request_key=?", key)
        if row is not None:
            return await self._previous(tx, row, digest)
        await tx.execute(
            "INSERT INTO mw_idempotency(actor_key,operation,request_key,request_digest,state,created_at_ms) VALUES (?,?,?,?,'reserved',?)",
            (*key, digest, time.time_ns() // 1_000_000),
        )
        status, response = await command_handler(tx)
        await tx.execute(
            """UPDATE mw_idempotency SET state='completed',response_status=?,response_json=?,job_id=(SELECT job_id FROM mw_jobs WHERE job_id=?)
               WHERE actor_key=? AND operation=? AND request_key=?""",
            (status, json.dumps(response, ensure_ascii=False, allow_nan=False), response.get("job_id"), *key),
        )
        return status, response
