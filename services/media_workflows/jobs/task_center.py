"""Project independent engine pages and delegate versioned actions to their owner."""

import asyncio
import hashlib
import hmac
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.states import JOB_STATES
from services.media_workflows.stores.events import clean_event_text
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus

_OWNER = "library:default"
_ENGINE_IDS = ("media", "rapid", "dedup")
# Each engine keeps its own state names; a summary filter applies the names an engine knows.
# Native media must not import the dedup package, so its ScanTaskStatus names are repeated here
# and a contract test keeps both lists equal.
ENGINE_STATES = {
    "media": JOB_STATES,
    "rapid": frozenset(status.value for status in TaskStatus),
    "dedup": frozenset({"pending", "running", "paused", "completed", "failed", "cancelled"}),
}
_DEDUP_ACTIVE = {"pending", "running", "paused"}
_RAPID_RETRY = {"failed", "cancelled", "skipped"}
_RAPID_CANCEL = {
    "pending",
    "awaiting_confirmation",
    "detecting",
    "probing_native",
    "receiving",
    "resolving_openlist",
    "preflighting",
    "hashing",
    "rapiding",
    "uploading",
    "moving",
    "cleaning",
}


def _fields(value) -> dict:
    return asdict(value) if is_dataclass(value) else dict(value)


def _rapid_display_name(value: dict) -> str | None:
    """The file name the rapid page shows: the last segment of the recorded source path.

    A share task records the share link as its source path; that link, its share code and access code are
    never a display name, so such tasks have none.
    """
    path = str(value.get("source_path") or "")
    name = PurePosixPath(path).name
    if not name or clean_event_text(path) != path:
        return None
    return name


def _version(parts: tuple) -> str:
    return hashlib.sha256(json.dumps(parts, default=str, ensure_ascii=False).encode()).hexdigest()


class _RejectedAction(MediaWorkflowError):
    """The adapter checked a precondition or the owner explicitly declined the write."""


class _MissingRapidTask(NetdiskRapidError):
    """Rapid's original lookup failed before its action was called."""


def _check_version(current: str, expected: str) -> None:
    if not hmac.compare_digest(current.encode(), expected.encode()):
        raise _RejectedAction("REVISION_CONFLICT", "任务已变化，请刷新任务列表")


def _unsupported() -> MediaWorkflowError:
    return _RejectedAction("ACTION_NOT_SUPPORTED", "当前执行器不支持此任务操作")


def _unconfirmed() -> MediaWorkflowError:
    return MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "执行器尚无已确认的命令回执，请查看任务状态")


def _unknown_states(states: tuple[str, ...] | None, known: frozenset[str]) -> None:
    unknown = sorted(set(states or ()) - known)
    if unknown:
        raise MediaWorkflowError("VALIDATION_ERROR", "任务状态筛选包含未知状态", details={"field": "state", "unknown": unknown})


def _empty_page(engine: str) -> dict:
    return {"available": True, "items": [], "next_cursor": None, "total": None, "pagination": "offset" if engine == "dedup" else "cursor"}


class TaskCenter:
    def __init__(self, jobs, job_commands, *, rapid=None, dedup=None) -> None:
        self.jobs = jobs
        self.job_commands = job_commands
        self.engines = {"rapid": rapid, "dedup": dedup}

    @staticmethod
    def _media_view(job: dict) -> dict:
        job["engine"] = "media"
        job["task_id"] = job["job_id"]
        job["native_state"] = job["state"]
        job["version"] = f"media:{job['job_id']}:{job['revision']}"
        return job

    async def get(self, engine: str, task_id: str) -> dict:
        if engine == "media":
            return self._media_view(await self.jobs.get(task_id, owner_key=_OWNER))
        if engine not in self.engines:
            raise MediaWorkflowError("VALIDATION_ERROR", "未知的任务执行器")
        if (adapter := self.engines[engine]) is None:
            raise MediaWorkflowError("MEDIA_TASK_ENGINE_UNAVAILABLE", "任务执行器当前不可用")
        try:
            return await adapter.get(task_id)
        except _MissingRapidTask as exc:
            raise MediaWorkflowError("NOT_FOUND", "Rapid 任务不存在") from exc

    async def list(self, engine: str, filters: dict, *, partial_states: bool = False) -> dict:
        """List one engine; ``state`` is a tuple of that engine's state names.

        With ``partial_states`` (the summary) an engine keeps only the names it knows and answers an
        empty page when none remain; otherwise an unknown name is a validation error.
        """
        if engine not in _ENGINE_IDS:
            raise MediaWorkflowError("VALIDATION_ERROR", "未知的任务执行器")
        states = filters.get("state")
        if states is not None:
            if not partial_states:
                _unknown_states(states, ENGINE_STATES[engine])
            filters = {**filters, "state": tuple(state for state in states if state in ENGINE_STATES[engine])}
            if not filters["state"] and (engine == "media" or self.engines[engine] is not None):
                return _empty_page(engine)
        if engine == "media":
            supported = {"view", "kind", "state", "subject_ref", "origin", "trace_id", "limit", "cursor"}
            page = await self.jobs.list(owner_key=_OWNER, **{key: value for key, value in filters.items() if key in supported and value is not None})
            page["items"] = [self._media_view(job) for job in page["items"]]
            return {**page, "available": True, "pagination": "cursor", "total": page.get("total")}
        adapter = self.engines[engine]
        if adapter is None:
            return self._unavailable(engine)
        return {"available": True, **await adapter.list(filters)}

    @staticmethod
    def _unavailable(engine: str) -> dict:
        return {"available": False, "items": [], "next_cursor": None, "total": None, "warnings": [{"engine": engine, "code": "ENGINE_UNAVAILABLE"}]}

    async def summary(self, filters: dict) -> dict:
        _unknown_states(filters.get("state"), frozenset().union(*ENGINE_STATES.values()))
        responses = await asyncio.gather(*(self.list(engine, filters, partial_states=True) for engine in _ENGINE_IDS), return_exceptions=True)
        result = {
            engine: self._unavailable(engine) if isinstance(response, Exception) else response for engine, response in zip(_ENGINE_IDS, responses, strict=True)
        }
        result["warnings"] = [warning for engine in _ENGINE_IDS for warning in result[engine].get("warnings", [])]
        return result

    async def action(self, engine: str, task_id: str, action: str, expected_version: str, *, context=None, key: str | None = None) -> dict:
        if action not in {"cancel", "retry"}:
            raise _unsupported()
        if engine == "media":
            prefix = f"media:{task_id}:"
            raw = expected_version.removeprefix(prefix)
            if not expected_version.startswith(prefix) or not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
                raise MediaWorkflowError("REVISION_CONFLICT", "原生任务版本无效")
            if context is None or key is None:
                raise MediaWorkflowError("VALIDATION_ERROR", "任务操作需要管理员和幂等键")
            _, result = await self.job_commands.update(context, key, action, task_id, {"expected_revision": int(raw)})
            return {"engine": "media", **result}
        adapter = self.engines.get(engine)
        if context is None and key is None:
            if adapter is None:
                raise _unsupported()
            return {"engine": engine, **await adapter.action(task_id, action, expected_version)}
        if context is None or key is None:
            raise MediaWorkflowError("VALIDATION_ERROR", "任务操作需要管理员和幂等键")
        return await self._external_action(context.actor_key, key, engine, adapter, task_id, action, expected_version)

    async def _external_action(self, actor: str, key: str, engine: str, adapter, task_id: str, action: str, version: str) -> dict:
        requests = self.job_commands.requests
        command = {"engine": engine, "task_id": task_id, "action": action, "expected_version": version}
        dispatch = False

        async def reserve(_tx):
            nonlocal dispatch
            if adapter is None:
                raise _unsupported()
            dispatch = True
            return 202, {}

        # The owner commits to a different store. Only the caller that durably reserved the command can dispatch it.
        await requests.execute(actor, "task-center.dispatch", key, command, reserve)
        if dispatch:
            try:
                result = await adapter.action(task_id, action, version)
            except _MissingRapidTask:
                status, receipt = 404, {"code": "NOT_FOUND", "message": "Rapid 任务不存在"}
            except _RejectedAction as exc:
                status = 404 if exc.code == "NOT_FOUND" else 409
                receipt = {"code": exc.code, "message": exc.message, "details": exc.details, "retryable": exc.retryable}
            except Exception as exc:
                raise _unconfirmed() from exc
            else:
                status = 200
                receipt = {"engine": engine, **{field: value.isoformat() if isinstance(value, datetime) else value for field, value in result.items()}}

            async def record(_tx):
                return status, receipt

            try:
                await requests.execute(actor, "task-center.receipt", key, command, record)
            except Exception as exc:
                raise _unconfirmed() from exc
        else:
            recorded = await requests.replay(actor, "task-center.receipt", key, command)
            if recorded is None:
                raise _unconfirmed()
            status, receipt = recorded
        if status != 200:
            raise MediaWorkflowError(**receipt)
        return receipt


class RapidTaskCenter:
    def __init__(self, facade) -> None:
        self.facade = facade
        self._lock = asyncio.Lock()

    async def _view(self, row) -> dict:
        value = _fields(row)
        task_id, state = value["task_id"], value["status"]
        attempts = await self.facade.list_attempts(task_id)
        run_no = max((_fields(attempt)["run_no"] for attempt in attempts), default=0)
        return {
            "task_id": task_id,
            "engine": "rapid",
            "native_state": state,
            "version": _version(("rapid", task_id, run_no, state, value.get("updated_at"))),
            "actions": {"cancel": state in _RAPID_CANCEL, "retry": state in _RAPID_RETRY},
            "display_name": _rapid_display_name(value),
            **{field: value.get(field) for field in ("provider", "created_at", "updated_at", "progress_bytes", "total_bytes", "error_code")},
        }

    async def list(self, filters: dict) -> dict:
        rows, cursor = await self.facade.list_task_page(
            limit=filters.get("limit", 50),
            cursor=filters.get("cursor"),
            status=filters.get("state"),
            order="desc",
            q=filters.get("query"),
        )
        return {"items": [await self._view(row) for row in rows], "next_cursor": cursor, "total": None, "pagination": "cursor"}

    async def get(self, task_id: str) -> dict:
        try:
            row = await self.facade.get_task(task_id)
        except NetdiskRapidError as exc:
            if exc.code == "TASK_NOT_FOUND":
                raise _MissingRapidTask(exc.code, exc.message) from exc
            raise
        return await self._view(row)

    async def action(self, task_id: str, action: str, version: str) -> dict:
        async with self._lock:
            view = await self.get(task_id)
            _check_version(view["version"], version)
            if not view["actions"].get(action):
                raise _unsupported()
            if action == "cancel":
                return await self._view(await self.facade.cancel_task(task_id))
            receipt = _fields(await self.facade.retry_task(task_id))
            return {name: receipt.get(name) for name in ("task_id", "status", "error_code")}


class DedupTaskCenter:
    def __init__(self, scanner, task_store) -> None:
        self.scanner = scanner
        self.task_store = task_store
        self._lock = asyncio.Lock()

    @staticmethod
    def _view(row) -> dict:
        value = _fields(row)
        task_id, state = value["task_id"], value["status"]
        return {
            "task_id": task_id,
            "engine": "dedup",
            "native_state": state,
            "version": _version(("dedup", task_id, state, value.get("created_at"), value.get("started_at"), value.get("completed_at"))),
            "actions": {"cancel": state in _DEDUP_ACTIVE, "retry": False},
            **{field: value.get(field) for field in ("created_at", "started_at", "completed_at", "progress", "scanned_count", "total_count")},
        }

    async def list(self, filters: dict) -> dict:
        limit, state = filters.get("limit", 50), filters.get("state")
        token = _version(("dedup", state))
        cursor = filters.get("cursor")
        offset = 0
        if cursor is not None:
            prefix, _, raw = cursor.partition(":")
            if prefix != token or not raw.isascii() or not raw.isdecimal() or len(raw) > 9:
                raise MediaWorkflowError("INVALID_CURSOR", "去重任务游标与筛选条件不一致")
            offset = int(raw)
        rows = await self.task_store.list_tasks(status=state, limit=offset + limit + 1)
        return {
            "items": [self._view(row) for row in rows[offset : offset + limit]],
            "total": None,
            "pagination": "offset",
            "next_cursor": f"{token}:{offset + limit}" if len(rows) > offset + limit else None,
        }

    async def get(self, task_id: str) -> dict:
        current = await self.scanner.get_task_status(task_id)
        if current is None:
            raise _RejectedAction("NOT_FOUND", "去重任务不存在")
        return self._view(current)

    async def action(self, task_id: str, action: str, version: str) -> dict:
        if action != "cancel":
            raise _unsupported()
        async with self._lock:
            view = await self.get(task_id)
            _check_version(view["version"], version)
            if not view["actions"]["cancel"]:
                raise _unsupported()
            if not await self.scanner.cancel_task(task_id):
                raise _RejectedAction("NOT_FOUND", "去重任务已无法取消")
            return {"task_id": task_id, "cancelled": True}
