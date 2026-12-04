"""Plan and apply maintenance against one checked native media database."""

import fcntl
import hashlib
import hmac
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import RetentionConfig
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import wall_time_ms

_DAY_MS = 86_400_000
_TERMINAL = "'succeeded','partial_success','failed','cancelled'"


@contextmanager
def _maintenance_guard(db_path: Path, lock: int) -> Iterator[None]:
    path = Path(db_path).resolve()
    lock_path = path.with_name(f"{path.name}.maintenance.lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, lock | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise MediaWorkflowError("MEDIA_RUNTIME_ACTIVE", "媒体运行时或维护已持有数据库锁") from exc
        yield
    finally:
        os.close(fd)


def runtime_maintenance_guard(db_path: Path):
    return _maintenance_guard(db_path, fcntl.LOCK_SH)


def offline_maintenance_guard(db_path: Path):
    return _maintenance_guard(db_path, fcntl.LOCK_EX)


class RetentionService:
    def __init__(self, db: Db, *, clock: Callable[[], int] = wall_time_ms) -> None:
        self.db = db
        self.clock = clock

    @staticmethod
    async def _protected_references(tx: SqlTransaction) -> set[str]:
        # Retried jobs read their original input and checkpoints after retry clears their result.
        rows = await tx.fetchall(
            f"""WITH documents(body) AS (
                 SELECT input_json FROM mw_jobs WHERE state NOT IN ('succeeded','cancelled')
                 UNION ALL SELECT result_json FROM mw_jobs WHERE state NOT IN ({_TERMINAL})
                 UNION ALL SELECT s.checkpoint_json FROM mw_job_steps s JOIN mw_jobs j USING(job_id) WHERE j.state NOT IN ('succeeded','cancelled')
                 UNION ALL SELECT input_json FROM mw_plans
                 UNION ALL SELECT before_json FROM mw_plan_actions
                 UNION ALL SELECT after_json FROM mw_plan_actions
                 UNION ALL SELECT options_json FROM mw_strm_profiles
                 UNION ALL SELECT intent_json FROM mw_operation_receipts
                 UNION ALL SELECT receipt_json FROM mw_operation_receipts
               ) SELECT DISTINCT value FROM documents,json_tree(body) WHERE type='text'"""
        )
        return {row[0] for row in rows}

    @staticmethod
    async def _automatic_analyses(tx: SqlTransaction, cutoff: int, protected: set[str]) -> list:
        # Only completed automatic subscription evidence can expire. Its latest scan,
        # corrections, current inventory and every plan keep their original provenance.
        return await tx.fetchall(
            """SELECT a.analysis_id,a.snapshot_id FROM mw_analyses a
               JOIN mw_jobs j ON j.job_id=a.job_id JOIN mw_jobs p ON p.job_id=j.parent_job_id
               JOIN mw_snapshots s ON s.snapshot_id=a.snapshot_id
               WHERE a.state='complete' AND a.revision=1 AND a.confirmed_revision=1
                 AND j.kind='library.analyze' AND j.state='succeeded'
                 AND p.kind='subscription.run' AND p.state='succeeded'
                 AND json_type(j.input_json,'$.subscription_context')='object' AND s.finished_at_ms<?
                 AND a.analysis_id NOT IN (SELECT value FROM json_each(?))
                 AND a.job_id NOT IN (SELECT value FROM json_each(?))
                 AND NOT EXISTS(SELECT 1 FROM mw_media_matches m WHERE m.analysis_id=a.analysis_id AND (
                   m.revision<>1 OR m.decision IN ('manual','review')
                   OR json_type(m.evidence_json,'$.correction') IS NOT NULL
                   OR json_type(m.evidence_json,'$.organization') IS NOT NULL
                   OR m.match_id IN (SELECT value FROM json_each(?))
                   OR EXISTS(SELECT 1 FROM mw_episode_files e WHERE e.match_id=m.match_id)))
                 AND NOT EXISTS(SELECT 1 FROM mw_plans plan WHERE plan.analysis_id=a.analysis_id OR plan.snapshot_id=a.snapshot_id)
                 AND EXISTS(
                   SELECT 1 FROM mw_analyses newer JOIN mw_jobs n ON n.job_id=newer.job_id
                   JOIN mw_jobs np ON np.job_id=n.parent_job_id JOIN mw_snapshots ns ON ns.snapshot_id=newer.snapshot_id
                   WHERE np.subject_ref=p.subject_ref AND np.owner_key=p.owner_key AND np.kind='subscription.run' AND np.state='succeeded'
                     AND newer.state='complete' AND newer.confirmed_revision=newer.revision
                     AND ns.binding_id=s.binding_id AND ns.root_id=s.root_id
                     AND (np.created_at_ms,np.job_id)>(p.created_at_ms,p.job_id))
               ORDER BY a.analysis_id""",
            (cutoff, json.dumps(sorted(protected)), json.dumps(sorted(protected)), json.dumps(sorted(protected))),
        )

    async def _selection(self, tx: SqlTransaction) -> dict:
        config = await tx.fetchone(
            """SELECT c.revision,c.payload_json,r.events_pruned_through_id
               FROM mw_runtime_control r JOIN mw_config_versions c ON c.revision=r.active_config_revision WHERE r.singleton=1"""
        )
        policy = RetentionConfig.model_validate(json.loads(config["payload_json"]).get("retention", {}))
        now = self.clock()
        protected = await self._protected_references(tx)
        automatic = await self._automatic_analyses(tx, now - policy.snapshot_days * _DAY_MS, protected)
        events = await tx.fetchall(
            f"""SELECT e.event_id FROM mw_job_events e LEFT JOIN mw_jobs j ON j.job_id=e.job_id
                WHERE e.created_at_ms<?
                  AND (e.job_id IS NULL OR (j.state IN ({_TERMINAL}) AND j.kind NOT LIKE 'legacy.%'))
                  AND NOT EXISTS(SELECT 1 FROM mw_outbox d WHERE d.source_event_id=e.event_id)
                  AND NOT EXISTS(SELECT 1 FROM mw_operation_receipts r WHERE r.operation_key=e.operation_key)
                ORDER BY e.event_id""",
            (now - policy.event_days * _DAY_MS,),
        )
        snapshots = await tx.fetchall(
            f"""SELECT s.snapshot_id FROM mw_snapshots s JOIN mw_jobs j ON j.job_id=s.job_id
                WHERE s.finished_at_ms<? AND s.state<>'scanning' AND j.state IN ({_TERMINAL})
                  AND NOT EXISTS(SELECT 1 FROM mw_analyses a WHERE a.snapshot_id=s.snapshot_id
                    AND a.analysis_id NOT IN (SELECT value FROM json_each(?)))
                  AND NOT EXISTS(SELECT 1 FROM mw_plans p WHERE p.snapshot_id=s.snapshot_id)
                  AND s.snapshot_id NOT IN (SELECT value FROM json_each(?))
                  AND s.job_id NOT IN (SELECT value FROM json_each(?))
                  AND NOT EXISTS(
                    SELECT 1 FROM mw_jobs active
                    WHERE active.state NOT IN ({_TERMINAL}) AND (
                        active.parent_job_id=s.job_id
                        OR EXISTS(SELECT 1 FROM json_tree(active.input_json) WHERE value=s.snapshot_id)
                        OR EXISTS(SELECT 1 FROM json_tree(active.result_json) WHERE value=s.snapshot_id)
                    )
                  )
                ORDER BY s.snapshot_id""",
            (
                now - policy.snapshot_days * _DAY_MS,
                json.dumps([row["analysis_id"] for row in automatic]),
                json.dumps(sorted(protected)),
                json.dumps(sorted(protected)),
            ),
        )
        attempts = await tx.fetchall(
            f"""SELECT a.job_id,a.attempt_no FROM mw_job_attempts a JOIN mw_jobs j USING(job_id)
                WHERE j.state IN ({_TERMINAL}) AND j.finished_at_ms<? AND j.kind NOT LIKE 'legacy.%'
                  AND a.attempt_no<j.attempt_no
                  AND NOT EXISTS(SELECT 1 FROM mw_job_events e WHERE e.job_id=a.job_id AND e.attempt_no=a.attempt_no)
                  AND NOT EXISTS(SELECT 1 FROM mw_operation_receipts r WHERE r.job_id=a.job_id)
                ORDER BY a.job_id,a.attempt_no""",
            (now - policy.job_days * _DAY_MS,),
        )
        return {
            "config_revision": config["revision"],
            "events_pruned_through_id": config["events_pruned_through_id"],
            "events": [row[0] for row in events],
            "snapshots": [row[0] for row in snapshots],
            "analyses": [row["analysis_id"] for row in automatic if row["snapshot_id"] in {snapshot[0] for snapshot in snapshots}],
            "attempts": [tuple(row) for row in attempts],
        }

    @staticmethod
    def _view(selection: dict) -> dict:
        return {
            "digest": hashlib.sha256(json.dumps(selection, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "counts": {item: len(selection[item]) for item in ("events", "snapshots", "attempts")},
            "events_pruned_through_id": max(selection["events_pruned_through_id"], max(selection["events"], default=0)),
        }

    async def preview(self) -> dict:
        async with self.db.transaction() as tx:
            return self._view(await self._selection(tx))

    async def apply(self, digest: str) -> dict:
        async with self.db.transaction() as tx:
            selection = await self._selection(tx)
            result = self._view(selection)
            if not hmac.compare_digest(digest.encode(), result["digest"].encode()):
                raise MediaWorkflowError("RETENTION_STALE", "维护选集已变化，请重新预览")
            snapshot_ids = json.dumps(selection["snapshots"])
            analysis_ids = json.dumps(selection["analyses"])
            for table in ("mw_media_matches", "mw_analyses"):
                await tx.execute(f"DELETE FROM {table} WHERE analysis_id IN (SELECT value FROM json_each(?))", (analysis_ids,))
            for table in ("mw_snapshot_entries", "mw_scan_cursors", "mw_snapshots"):
                await tx.execute(f"DELETE FROM {table} WHERE snapshot_id IN (SELECT value FROM json_each(?))", (snapshot_ids,))
            await tx.execute("DELETE FROM mw_job_events WHERE event_id IN (SELECT value FROM json_each(?))", (json.dumps(selection["events"]),))
            await tx.execute(
                """DELETE FROM mw_job_attempts WHERE (job_id,attempt_no) IN
                   (SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?))""",
                (json.dumps(selection["attempts"]),),
            )
            await tx.execute(
                "UPDATE mw_runtime_control SET events_pruned_through_id=? WHERE singleton=1",
                (result["events_pruned_through_id"],),
            )
            return result

    async def status(self) -> dict:
        control = await self.db.fetchone(
            """SELECT runtime_instance_id,active_config_revision,queue_paused,scheduler_paused,events_pruned_through_id,
               (SELECT COUNT(*) FROM mw_jobs WHERE state IN ('running','cancel_requested','reconciling')) AS active_jobs,
               (SELECT COUNT(*) FROM mw_operation_receipts WHERE state IN ('dispatched','unknown')) AS unresolved_operations
               FROM mw_runtime_control WHERE singleton=1"""
        )
        result = dict(control)
        result["queue_paused"] = bool(result["queue_paused"])
        result["scheduler_paused"] = bool(result["scheduler_paused"])
        return result
