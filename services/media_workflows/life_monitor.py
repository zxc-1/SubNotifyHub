"""Persist the 115 life feed and schedule verified STRM syncs after a quiet period."""

from __future__ import annotations

import asyncio
from hashlib import sha256

from pydantic import ValidationError

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from domain.media_workflows.states import TERMINAL_JOB_STATES
from integrations.media_workflows.life_events import SYNC_BEHAVIORS
from services.media_workflows.life_monitor_models import LifeMonitorConfig
from services.media_workflows.strm.generator import cloud_parents

_CONFIG = "SELECT revision,definition_json FROM mw_life_monitor_config WHERE singleton=1"
_ACCOUNTS = """SELECT b.binding_id,b.state FROM mw_bindings b LEFT JOIN mw_cloud_accounts a USING(binding_id)
    WHERE b.provider_id='pan115' AND b.state<>'retired' AND (a.binding_id IS NULL OR a.enabled=1) ORDER BY b.binding_id"""
_PENDING = """SELECT * FROM mw_life_monitor_pending WHERE binding_id=? AND due_at_ms<=?
    ORDER BY due_at_ms,event_time,event_id LIMIT 64"""
_CURSOR = "SELECT * FROM mw_life_monitor_cursors WHERE binding_id=?"


class LifeMonitor:
    def __init__(self, db, requests, drive, strm_tasks, source, *, instance_id: str = "native:life-monitor"):
        self.db = db
        self.requests = requests
        self.drive = drive
        self.strm_tasks = strm_tasks
        self.source = source
        self.instance_id = instance_id
        self._lock = asyncio.Lock()

    @staticmethod
    async def _read_config(executor):
        row = await executor.fetchone(_CONFIG)
        return row["revision"], LifeMonitorConfig.model_validate_json(row["definition_json"])

    async def status(self, *, tx=None):
        if tx is None:
            async with self.db.transaction() as read_tx:
                return await self.status(tx=read_tx)
        revision, config = await self._read_config(tx)
        accounts = []
        for binding_id in config.binding_ids:
            cursor = await tx.fetchone(_CURSOR, (binding_id,))
            pending = await tx.fetchone("SELECT count(*) FROM mw_life_monitor_pending WHERE binding_id=?", (binding_id,))
            blocked = await tx.fetchall(
                """SELECT DISTINCT j.job_id,j.state,j.error_code
                   FROM mw_life_monitor_dispatches d JOIN mw_jobs j USING(job_id)
                   WHERE d.binding_id=? AND j.state IN ('failed','partial_success','cancelled','waiting_review')
                   ORDER BY j.job_id""",
                (binding_id,),
            )
            accounts.append(
                {
                    "binding_id": binding_id,
                    "cursor": dict(time=cursor["event_time"], id=cursor["event_id"]) if cursor else None,
                    "last_poll_at_ms": cursor["last_poll_at_ms"] if cursor else None,
                    "error_code": cursor["error_code"] if cursor else None,
                    "pending_count": pending[0],
                    "blocked_jobs": [dict(job) for job in blocked],
                }
            )
        return {"revision": revision, "config": config.model_dump(), "accounts": accounts}

    async def configure(self, context, key, revision, patch, *, restart=False):
        async def command(tx):
            current_revision, current = await self._read_config(tx)
            if revision != current_revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "115 生活事件监控配置已变化")
            try:
                config = LifeMonitorConfig.model_validate({**current.model_dump(), **patch})
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "115 账号、监控目录或轮询设置无效") from None
            if {"binding_ids", "watch_dirs"} & patch.keys():
                available = {row["binding_id"] for row in await tx.fetchall(_ACCOUNTS)}
                if (set(config.binding_ids) | config.watch_dirs.keys()) - available:
                    raise MediaWorkflowError("VALIDATION_ERROR", "生活事件监控只支持启用的 115 账号")
            await tx.execute(
                "UPDATE mw_life_monitor_config SET revision=revision+1,definition_json=? WHERE singleton=1",
                (config.model_dump_json(),),
            )
            if restart or config.enabled and not current.enabled:
                await tx.execute("UPDATE mw_life_monitor_cursors SET last_poll_at_ms=NULL,error_code=NULL")
            return 200, await self.status(tx=tx)

        return await self.requests.execute(
            context.actor_key, "life-monitor.configure", key, {"expected_revision": revision, "patch": patch, "restart": restart}, command
        )

    async def tick(self, now_ms: int) -> int:
        async with self._lock:
            revision, config = await self._read_config(self.db)
            paused = await self.db.fetchone("SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1")
            if not config.enabled or paused[0]:
                return 0
            allowed = {row["binding_id"] for row in await self.db.fetchall(_ACCOUNTS)}
            count = 0
            for binding_id in config.binding_ids:
                if binding_id not in allowed:
                    continue
                try:
                    if not await self._poll(binding_id, now_ms, revision, config):
                        continue
                    for event in await self.db.fetchall(_PENDING, (binding_id, now_ms)):
                        count += await self._apply(event, now_ms, revision, config)
                except MediaWorkflowError as exc:
                    if exc.code == "MEDIA_DB_BUSY":
                        raise
                    async with self.db.transaction() as tx:
                        if await self._admitted(tx, revision):
                            await tx.execute(
                                "UPDATE mw_life_monitor_cursors SET last_poll_at_ms=?,error_code=? WHERE binding_id=?",
                                (now_ms, exc.code, binding_id),
                            )
            return count

    @staticmethod
    async def _admitted(tx, revision):
        row = await tx.fetchone(
            """SELECT 1 FROM mw_life_monitor_config c JOIN mw_runtime_control r USING(singleton)
               WHERE c.revision=? AND r.scheduler_paused=0""",
            (revision,),
        )
        return row is not None

    async def _poll(self, binding_id, now_ms, revision, config):
        async with self.db.transaction() as tx:
            if not await self._admitted(tx, revision):
                return False
            await tx.execute(
                "INSERT INTO mw_life_monitor_cursors(binding_id,event_time,event_id) VALUES(?,?,0) ON CONFLICT DO NOTHING",
                (binding_id, now_ms // 1000),
            )
            state = await tx.fetchone(_CURSOR, (binding_id,))
        if state["last_poll_at_ms"] is not None and state["last_poll_at_ms"] + config.poll_seconds * 1000 > now_ms:
            return state["error_code"] is None

        cursor = (state["event_time"], state["event_id"])
        events = [event for event in await self.source(binding_id, cursor) if event.cursor > cursor]
        due = now_ms + config.debounce_seconds * 1000
        async with self.db.transaction() as tx:
            if not await self._admitted(tx, revision):
                return False
            latest = await tx.fetchone(_CURSOR, (binding_id,))
            if dict(latest) != dict(state):
                return False
            for event in sorted(events, key=lambda item: item.cursor):
                if event.behavior_type not in SYNC_BEHAVIORS or event.file_id is None:
                    continue
                await tx.execute(
                    """INSERT INTO mw_life_monitor_pending(binding_id,file_id,event_time,event_id,behavior_type,parent_id,due_at_ms)
                       VALUES(?,?,?,?,?,?,?) ON CONFLICT(binding_id,file_id) DO UPDATE SET
                       event_time=excluded.event_time,event_id=excluded.event_id,behavior_type=excluded.behavior_type,
                       parent_id=excluded.parent_id,due_at_ms=excluded.due_at_ms
                       WHERE (excluded.event_time,excluded.event_id)>(mw_life_monitor_pending.event_time,mw_life_monitor_pending.event_id)""",
                    (binding_id, event.file_id, *event.cursor, event.behavior_type, event.parent_id, due),
                )
            updated = max((event.cursor for event in events), default=cursor)
            await tx.execute(
                """UPDATE mw_life_monitor_cursors SET event_time=?,event_id=?,last_poll_at_ms=?,error_code=NULL WHERE binding_id=?""",
                (*updated, now_ms, binding_id),
            )
        return True

    async def _ancestors(self, binding_id, file_id):
        try:
            entry = await self.drive.stat(binding_id, file_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                return set()
            raise
        if (entry.binding_id, entry.file_id) != (binding_id, file_id):
            raise MediaWorkflowError("SOURCE_CHANGED", "115 生活事件中的文件身份已变化")
        ancestors = {parent.file_id for parent in await cloud_parents(self.drive, entry)} if file_id != "0" else {"0"}
        if entry.is_dir:
            ancestors.add(file_id)
        return ancestors

    async def _targets(self, event, config):
        binding_id, file_id = event["binding_id"], event["file_id"]
        await self.drive.verify_binding(binding_id)
        paths = await self._ancestors(binding_id, file_id)
        watch_dirs = set(config.watch_dirs.get(binding_id, []))
        if event["behavior_type"] in {5, 6, 20, 22}:
            # A moved folder can carry artifacts even when none use its own ID as a leaf.
            owners = await self.db.fetchall(
                """WITH RECURSIVE descendants(file_id) AS (
                       VALUES(?) UNION SELECT f.file_id FROM mw_cloud_files f
                       JOIN descendants d ON d.file_id=f.parent_id WHERE f.binding_id=?
                   )
                   SELECT DISTINCT tm.task_id FROM descendants d JOIN mw_artifacts a ON a.file_id=d.file_id
                   JOIN mw_strm_task_mappings tm USING(profile_id)
                   WHERE a.binding_id=? AND a.state='committed'""",
                (file_id, binding_id, binding_id),
            )
        else:
            owners = []
        rows = await self.db.fetchall(
            """SELECT t.task_id,t.revision,p.cloud_root_id FROM mw_strm_tasks t JOIN mw_strm_task_mappings tm USING(task_id)
               JOIN mw_strm_profiles p USING(profile_id) WHERE p.binding_id=? AND p.enabled=1 AND p.archived_at_ms IS NULL
               AND t.archived=0 AND json_extract(t.definition_json,'$.enabled')=1 ORDER BY t.task_id""",
            (binding_id,),
        )
        owned = {row["task_id"] for row in owners}
        in_watch = not watch_dirs or not watch_dirs.isdisjoint(paths)
        return {row["task_id"]: row["revision"] for row in rows if row["task_id"] in owned or in_watch and row["cloud_root_id"] in paths}

    async def _apply(self, event, now_ms, revision, config):
        binding_id, file_id = event["binding_id"], event["file_id"]
        cursor = (event["event_time"], event["event_id"])
        targets = await self._targets(event, config)
        async with self.db.transaction() as tx:
            current = await tx.fetchone("SELECT * FROM mw_life_monitor_pending WHERE binding_id=? AND file_id=?", (binding_id, file_id))
            if not current or dict(current) != dict(event) or not await self._admitted(tx, revision):
                return 0
            previous = await tx.fetchall(
                """SELECT d.*,j.state FROM mw_life_monitor_dispatches d JOIN mw_jobs j USING(job_id) WHERE d.binding_id=? AND d.file_id=?""",
                (binding_id, file_id),
            )
            waiting = any(row["state"] not in TERMINAL_JOB_STATES for row in previous)
            dispatched = {row["task_id"]: row for row in previous if (row["event_time"], row["event_id"]) == cursor}
            count = 0
            config_revision = (await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1"))[0]
            for task_id, task_revision in targets.items():
                if task_id in dispatched:
                    waiting |= dispatched[task_id]["state"] != "succeeded"
                    continue
                task = await self.strm_tasks.get(task_id, tx=tx)
                if task["revision"] != task_revision or await self.strm_tasks._active(tx, task_id):
                    waiting = True
                    continue
                fingerprint = sha256(f"{binding_id}:{file_id}:{cursor[0]}:{cursor[1]}:{task_id}".encode()).hexdigest()
                key = f"life-monitor:{fingerprint}"
                context = CommandContext("system:life-monitor", "system", key, fingerprint[:16], self.instance_id)
                job = await self.strm_tasks._enqueue(tx, task, context, config_revision, key)
                await tx.execute(
                    """INSERT INTO mw_life_monitor_dispatches(binding_id,file_id,task_id,event_time,event_id,job_id)
                       VALUES(?,?,?,?,?,?) ON CONFLICT(binding_id,file_id,task_id) DO UPDATE SET
                       event_time=excluded.event_time,event_id=excluded.event_id,job_id=excluded.job_id""",
                    (binding_id, file_id, task_id, *cursor, job["job_id"]),
                )
                waiting = True
                count += int(job["created"])
            if not waiting:
                await tx.execute("DELETE FROM mw_life_monitor_pending WHERE binding_id=? AND file_id=?", (binding_id, file_id))
            elif any(row["state"] in TERMINAL_JOB_STATES - {"succeeded"} for row in dispatched.values()):
                await tx.execute(
                    "UPDATE mw_life_monitor_pending SET due_at_ms=? WHERE binding_id=? AND file_id=?",
                    (now_ms + config.poll_seconds * 1000, binding_id, file_id),
                )
            return count
