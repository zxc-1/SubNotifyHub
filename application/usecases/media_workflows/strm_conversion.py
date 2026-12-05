"""Durable batch conversion for STRM files already present in authorized local directories."""

import asyncio
import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.strm import conversion
from services.media_workflows.strm.paths import path_key

KIND = "strm.convert"
_SUBJECT = "strm-conversion"
_STEP = "convert"
_PURPOSE = "legacy_strm_backup"


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _missing():
    return MediaWorkflowError("NOT_FOUND", "STRM 转换任务不存在")


class StrmConversionCommands:
    def __init__(self, db, jobs, requests, receipts, roots):
        self.db, self.jobs, self.requests, self.receipts, self.roots = db, jobs, requests, receipts, roots
        self.secrets = SecretsStore(db, requests.vault)

    async def browse(self, path):
        return await asyncio.to_thread(conversion.browse, path, self.roots)

    async def samples(self, path):
        return await asyncio.to_thread(conversion.samples, path, self.roots)

    async def create(self, context, key, body):
        operation = KIND + ".create"
        if previous := await self.requests.replay(context.actor_key, operation, key, body):
            return previous
        root = Path(body["scan_dir"])
        mappings, replacement = body.get("param_mappings", []), body.get("url_replace")
        conversion.convert_url("http://example.invalid/", mappings, replacement)
        manifest = await asyncio.to_thread(conversion.manifest, root, self.roots, mappings, replacement)
        if not manifest:
            raise MediaWorkflowError("NOT_FOUND", "目录下没有 STRM 文件")

        async def command(tx):
            reference = await self.secrets.put(
                {"mappings": mappings, "replacement": replacement},
                purpose=_PURPOSE,
                owner_ref=_SUBJECT,
                created_at_ms=self.jobs.clock(),
                tx=tx,
            )
            config = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            data = {"root": str(root), "manifest": manifest, "manifest_hash": _digest(manifest), "secret_ref": reference}
            receipt = await self.jobs.create_in(tx, JobCommand(KIND, _SUBJECT, uuid4().hex, data, config[0], LIBRARY_OWNER, context))
            row = await self._get(tx, receipt.job_id)
            return 202, {"job_id": receipt.job_id, **await self._view(tx, row)}

        return await self.requests.execute(context.actor_key, operation, key, body, command)

    async def _get(self, tx, task_id):
        row = await tx.fetchone("SELECT * FROM mw_jobs WHERE job_id=? AND owner_key=? AND kind=? AND subject_ref=?", (task_id, LIBRARY_OWNER, KIND, _SUBJECT))
        if row is None:
            raise _missing()
        return row

    async def _counts(self, tx, task_id):
        rows = await tx.fetchall("SELECT state,receipt_json FROM mw_operation_receipts WHERE job_id=? AND kind=?", (task_id, KIND))
        counts = {"converted": 0, "unchanged": 0, "failed": 0, "cancelled": 0}
        for row in rows:
            if row["state"] in {"confirmed", "rejected"}:
                result = json.loads(row["receipt_json"])
                counts[result.get("outcome", "failed")] += 1
        return counts

    async def _view(self, tx, row):
        counts = await self._counts(tx, row["job_id"])
        result = None
        if row["state"] in TERMINAL_JOB_STATES:
            errors = await tx.fetchall(
                """SELECT json_extract(intent_json,'$.path') AS path, json_extract(receipt_json,'$.error_code') AS code
                   FROM mw_operation_receipts
                   WHERE job_id=? AND kind=? AND state='rejected' AND json_extract(receipt_json,'$.outcome') IS NULL
                   ORDER BY path LIMIT 50""",
                (row["job_id"], KIND),
            )
            result = {**counts, "errors": [dict(error) for error in errors]}
        total = len(json.loads(row["input_json"])["manifest"])
        started = await tx.fetchone("SELECT min(started_at_ms) FROM mw_job_attempts WHERE job_id=?", (row["job_id"],))
        processed = sum(counts.values())
        elapsed = (row["finished_at_ms"] or self.jobs.clock()) - (started[0] or row["created_at_ms"])
        return {
            "task_id": row["job_id"],
            "status": row["state"],
            "progress": 100 * processed // total if total else 0,
            "current_step": row["state"] if row["state"] != "running" else _STEP,
            "total_files": total,
            "processed_files": processed,
            "result": result,
            "error": row["error_code"],
            "created_at": row["created_at_ms"] / 1000,
            "started_at": started[0] / 1000 if started[0] is not None else None,
            "completed_at": row["finished_at_ms"] / 1000 if row["finished_at_ms"] is not None else None,
            "elapsed_time": max(0, elapsed) / 1000 if started[0] is not None else 0,
        }

    async def get(self, task_id):
        async with self.db.transaction() as tx:
            return await self._view(tx, await self._get(tx, task_id))

    async def history(self, *, limit=50, cursor=None):
        result = await self.jobs.list(kind=KIND, owner_key=LIBRARY_OWNER, subject_ref=_SUBJECT, limit=limit, cursor=cursor)
        async with self.db.transaction() as tx:
            items = []
            for item in result["items"]:
                try:
                    row = await self._get(tx, item["job_id"])
                except MediaWorkflowError as exc:
                    if exc.code != "NOT_FOUND":
                        raise
                    continue
                items.append(await self._view(tx, row))
        return {"items": items, "next_cursor": result["next_cursor"], "total": result["total"]}

    async def cancel(self, context, key, task_id):
        async def command(tx):
            row = await self._get(tx, task_id)
            await self.jobs.cancel_in(tx, task_id, row["revision"], owner_key=LIBRARY_OWNER, context=context)
            return 202, await self._view(tx, await self._get(tx, task_id))

        return await self.requests.execute(context.actor_key, KIND + ".cancel", key, {"task_id": task_id}, command)

    async def cleanup(self, context, key, max_age_hours):
        async def command(tx):
            cutoff = self.jobs.clock() - max_age_hours * 3_600_000
            count = await tx.execute(
                """UPDATE mw_jobs SET subject_ref=?,revision=revision+1
                   WHERE kind=? AND owner_key=? AND subject_ref=? AND finished_at_ms<=?
                     AND state IN ('succeeded','partial_success','failed','cancelled')""",
                (_SUBJECT + ":archived", KIND, LIBRARY_OWNER, _SUBJECT, cutoff),
            )
            return 200, {"deleted_count": count}

        return await self.requests.execute(context.actor_key, KIND + ".cleanup", key, {"max_age_hours": max_age_hours}, command)

    @staticmethod
    async def _check_unmanaged(tx, key):
        row = await tx.fetchone(
            """SELECT 1 FROM mw_artifacts WHERE path_key=?
               UNION ALL SELECT 1 FROM mw_share_play_sources WHERE path_key=?
               UNION ALL SELECT 1 FROM mw_operation_receipts
                 WHERE kind IN ('write_strm','relocate_strm','adopt_strm','remove_strm')
                   AND state IN ('prepared','dispatched','unknown')
                   AND (json_extract(intent_json,'$.path_key')=? OR json_extract(intent_json,'$.old_path_key')=?)
               LIMIT 1""",
            (key, key, key, key),
        )
        if row is not None:
            raise MediaWorkflowError("STRM_MANAGED_ARTIFACT", "受管 STRM 由其原任务维护，转换器无法安全改写")

    async def _file(self, execution, index, item, options):
        claim = execution.claim
        operation = f"{claim.job_id}:convert:{index}"
        prior = await self.receipts.get(operation)
        if prior and prior["state"] in {"confirmed", "rejected"}:
            return
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            await self.receipts.prepare_in(tx, operation, claim.job_id, _STEP, KIND, item, _digest(item))
        if item.get("error"):
            await self.receipts.reject(claim, operation, item["error"])
            return
        if not prior or prior["state"] == "prepared":
            await self.receipts.mark_dispatched(claim, operation)
        try:
            root = Path(execution.job["input"]["root"])
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                await self._check_unmanaged(tx, path_key(root / item["path"]))
                outcome = conversion.apply_file(
                    root,
                    self.roots,
                    item,
                    options["mappings"],
                    options["replacement"],
                    operation=operation,
                    dispatched=bool(prior and prior["state"] == "dispatched"),
                )
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            await self.receipts.reject(claim, operation, exc.code)
        else:
            await self.receipts.confirm(claim, operation, {"outcome": outcome})

    async def handle(self, execution):
        args = execution.job["input"]
        files = args["manifest"]
        if _digest(files) != args["manifest_hash"]:
            raise MediaWorkflowError("PLAN_STALE", "STRM 转换清单摘要不匹配")
        options = await self.secrets.get(args["secret_ref"], purpose=_PURPOSE, owner_ref=_SUBJECT, now_ms=self.jobs.clock())
        claim = execution.claim
        await self.jobs.checkpoint(claim, _STEP, {"total": len(files), "unit": "files"})
        for index, item in enumerate(files):
            await self._file(execution, index, item, options)
            await self.jobs.checkpoint(claim, _STEP, {"processed": index + 1, "total": len(files), "unit": "files"})
        counts = await self._counts(self.db, claim.job_id)
        if counts["failed"]:
            state = "partial_success" if counts["converted"] or counts["unchanged"] else "failed"
            return JobOutcome(state, counts, code="STRM_CONVERSION_FAILED")
        return JobOutcome("succeeded", counts)

    async def control(self, execution):
        claim = execution.claim
        args = execution.job["input"]
        root = Path(args["root"])
        async with self.db.transaction() as tx:
            row = await self.jobs.assert_fence(tx, claim)
            cancelled = row["cancel_requested_at_ms"] is not None
            timed_out = row["error_code"] == "TASK_TIMEOUT"
            pending = await tx.fetchall(
                "SELECT operation_key,intent_json FROM mw_operation_receipts WHERE job_id=? AND kind=? AND state='dispatched'", (claim.job_id, KIND)
            )
        for row in pending:
            operation, item = row["operation_key"], json.loads(row["intent_json"])
            try:
                outcome = conversion.apply_file(root, self.roots, item, (), None, operation=operation, dispatched=True, cancel=True)
            except MediaWorkflowError as exc:
                await self.receipts.reject(claim, operation, exc.code)
            else:
                if outcome != "cancelled":
                    await self.receipts.confirm(claim, operation, {"outcome": outcome})
                elif cancelled or timed_out:
                    await self.receipts.reject(claim, operation, "CANCELLED" if cancelled else "TASK_TIMEOUT", details={"outcome": "cancelled"})
                else:
                    # The original inode and digest prove that this dispatch never replaced the file.
                    async with self.db.transaction() as tx:
                        await self.jobs.assert_fence(tx, claim)
                        await tx.execute("UPDATE mw_operation_receipts SET state='prepared' WHERE operation_key=? AND state='dispatched'", (operation,))
        counts = await self._counts(self.db, claim.job_id)
        if cancelled:
            return JobOutcome("cancelled", counts)
        if timed_out:
            return JobOutcome("failed", counts, code="TASK_TIMEOUT")
        return JobOutcome("queued")
