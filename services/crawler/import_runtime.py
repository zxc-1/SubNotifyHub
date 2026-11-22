from __future__ import annotations

import asyncio
import hashlib
import shutil
import sqlite3
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.crawler.import_job_models import ImportApplyResult, ImportJob, ImportJobPhase
from services.crawler.import_models import ImportIssue, ImportPreview, ImportValidationError

ApplyRunner = Callable[["ImportRuntime", str], Awaitable[ImportApplyResult]]
PreviewRunner = Callable[["ImportRuntime", str], Awaitable[ImportPreview]]

_SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm")


@dataclass(slots=True)
class ImportSession:
    import_id: str
    total_rows: int | None
    expires_at: datetime | None = None
    source_path: Path | None = None
    staging_path: Path | None = None
    original_filename: str = ""
    file_type: str = ""
    file_size: int = 0
    file_sha256: str = ""
    blocked: bool = False
    errors: list[ImportIssue] | None = None
    status: str = "previewed"


class ImportSessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, ImportSession] = {}

    def create_preview(
        self,
        *,
        import_id: str,
        total_rows: int | None = None,
        source_path: str | Path | None = None,
        original_filename: str = "",
        file_type: str = "",
        file_size: int = 0,
        file_sha256: str = "",
        expires_at: datetime | str | None = None,
        blocked: bool = False,
        errors: list[ImportIssue] | None = None,
        status: str = "previewed",
    ) -> ImportSession:
        session = ImportSession(
            import_id=import_id,
            total_rows=total_rows,
            expires_at=_parse_expires_at(expires_at),
            source_path=Path(source_path) if source_path is not None else None,
            original_filename=original_filename,
            file_type=file_type,
            file_size=file_size,
            file_sha256=file_sha256,
            blocked=blocked,
            errors=list(errors or []),
            status=status,
        )
        self._sessions[import_id] = session
        return session

    def get(self, import_id: str) -> ImportSession:
        session = self._sessions.get(import_id)
        if session is None:
            raise ImportValidationError("IMPORT_ID_NOT_FOUND", "import session not found", details={"import_id": import_id})
        return session

    def mark_queued(self, import_id: str) -> None:
        self.get(import_id).status = "queued"

    def mark_running(self, import_id: str) -> None:
        self.get(import_id).status = "running"

    def mark_succeeded(self, import_id: str) -> None:
        session = self.get(import_id)
        _cleanup_session_files(session)
        session.status = "succeeded_used"

    def mark_preview_succeeded(self, import_id: str, *, total_rows: int | None = None, blocked: bool = False, errors: list[ImportIssue] | None = None) -> None:
        # preview job 成功：保留源文件（apply 仍需用），session 回到 previewed 供 apply 门禁放行。
        session = self.get(import_id)
        session.status = "previewed"
        if total_rows is not None:
            session.total_rows = total_rows
        session.blocked = blocked
        if errors is not None:
            session.errors = list(errors)

    def mark_failed_retryable(self, import_id: str) -> None:
        self.get(import_id).status = "failed_retryable"

    def mark_expired(self, import_id: str) -> None:
        session = self.get(import_id)
        _cleanup_session_files(session)
        session.status = "expired"

    def mark_staging(self, import_id: str, staging_path: str | Path) -> None:
        self.get(import_id).staging_path = Path(staging_path)

    def cleanup_expired(self, *, now: datetime | None = None) -> None:
        current = now or datetime.now(UTC)
        for session in list(self._sessions.values()):
            if session.expires_at is not None and session.expires_at <= current and session.status in {"previewed", "failed_retryable"}:
                _cleanup_session_files(session)
                session.status = "expired"


class ImportJobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, ImportJob] = {}
        self._history: dict[str, list[ImportJob]] = {}

    def create(self, *, import_id: str, total_rows: int | None, kind: str = "apply") -> ImportJob:
        job = ImportJob(
            job_id=f"job_{uuid4().hex}",
            import_id=import_id,
            status="queued",
            phase=None,
            progress_rows=0,
            total_rows=total_rows,
            started_at=None,
            finished_at=None,
            kind=kind,  # type: ignore[arg-type]
        )
        self._jobs[job.job_id] = job
        self._record(job)
        return deepcopy(job)

    def get(self, job_id: str) -> ImportJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise ImportValidationError("IMPORT_JOB_NOT_FOUND", "import job not found", details={"job_id": job_id})
        return deepcopy(job)

    def history(self, job_id: str) -> list[ImportJob]:
        return deepcopy(self._history.get(job_id, []))

    def has_active(self, *, kind: str | None = None) -> bool:
        # kind=None 时看全量 active job；传 kind 时只看该类型（A1：preview 与 apply 分别计数、互不阻塞）。
        return any(job.status in {"queued", "running"} and (kind is None or job.kind == kind) for job in self._jobs.values())

    def get_active(self, *, kind: str | None = None) -> ImportJob | None:
        # 返回最近创建的活跃 job（queued/running）供前端刷新/切页后 rehydrate。
        # dict 保留插入序，倒序取第一个活跃 job 即"当前进行中的导入"。
        for job in reversed(self._jobs.values()):
            if job.status in {"queued", "running"} and (kind is None or job.kind == kind):
                return deepcopy(job)
        return None

    async def mark_running(self, job_id: str, *, phase: ImportJobPhase, progress_rows: int, total_rows: int | None) -> ImportJob:
        job = self._existing(job_id)
        job.status = "running"
        job.phase = phase
        job.progress_rows = progress_rows
        job.total_rows = total_rows
        if job.started_at is None:
            job.started_at = _now_iso()
        self._record(job)
        return deepcopy(job)

    async def mark_succeeded(self, job_id: str, result: ImportApplyResult) -> ImportJob:
        job = self._existing(job_id)
        job.status = "succeeded"
        job.phase = "done"
        job.result = result
        job.error = None
        job.finished_at = _now_iso()
        if job.started_at is None:
            job.started_at = job.finished_at
        self._record(job)
        return deepcopy(job)

    async def mark_preview_succeeded(self, job_id: str, preview: ImportPreview) -> ImportJob:
        job = self._existing(job_id)
        job.status = "succeeded"
        job.phase = "done"
        job.preview = preview
        job.result = None
        job.error = None
        job.finished_at = _now_iso()
        if job.started_at is None:
            job.started_at = job.finished_at
        self._record(job)
        return deepcopy(job)

    async def mark_failed(self, job_id: str, issue: ImportIssue) -> ImportJob:
        job = self._existing(job_id)
        job.status = "failed"
        job.phase = "failed"
        job.error = issue
        job.result = None
        job.finished_at = _now_iso()
        if job.started_at is None:
            job.started_at = job.finished_at
        self._record(job)
        return deepcopy(job)

    def _existing(self, job_id: str) -> ImportJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise ImportValidationError("IMPORT_JOB_NOT_FOUND", "import job not found", details={"job_id": job_id})
        return job

    def _record(self, job: ImportJob) -> None:
        self._history.setdefault(job.job_id, []).append(deepcopy(job))


class ImportWorker:
    def __init__(self, runtime: "ImportRuntime") -> None:
        self._runtime = runtime
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._runner: asyncio.Task[Any] | None = None
        self._accepting = True

    async def start(self) -> None:
        if self._runner is None or self._runner.done():
            self._accepting = True
            self._runner = asyncio.create_task(self._run(), name="crawler-import-worker")

    async def enqueue(self, job_id: str) -> None:
        if not self._accepting:
            raise RuntimeError("crawler import worker is not accepting jobs")
        await self.start()
        await self._queue.put(job_id)

    async def join(self) -> None:
        await self._queue.join()

    async def shutdown(self) -> None:
        self._accepting = False
        if self._runner is not None:
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
        while not self._queue.empty():
            job_id = self._queue.get_nowait()
            try:
                await self._runtime._mark_job_shutdown_cancelled(job_id)
            finally:
                self._queue.task_done()

    async def _run(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                await self._runtime._run_job(job_id)
            finally:
                self._queue.task_done()


class ImportRuntime:
    def __init__(
        self,
        *,
        apply_runner: ApplyRunner | None = None,
        preview_runner: "PreviewRunner | None" = None,
        pool: Any | None = None,
        tmp_dir: str | Path | None = None,
        max_bytes: int = 1024 * 1024 * 1024,
    ) -> None:
        self.pool = pool
        self.tmp_dir = Path(tmp_dir) if tmp_dir is not None else None
        self.max_bytes = max_bytes
        self.jobs = ImportJobStore()
        self.sessions = ImportSessionStore()
        self.worker = ImportWorker(self)
        self._apply_runner = apply_runner or _default_apply_runner
        self._preview_runner = preview_runner or _default_preview_runner
        self._apply_lock = asyncio.Lock()

    async def start(self) -> None:
        await self.worker.start()

    async def shutdown(self) -> None:
        await self.worker.shutdown()
        self.sessions.cleanup_expired()

    async def submit_apply_job(self, import_id: str, *, confirm: bool) -> ImportJob:
        if confirm is not True:
            raise ImportValidationError("IMPORT_CONFIRM_REQUIRED", "confirm must be true")
        async with self._apply_lock:
            # A1：apply 只与其它 apply job 互斥；preview 只读，不阻塞 apply。
            if self.jobs.has_active(kind="apply"):
                raise ImportValidationError("IMPORT_IN_PROGRESS", "another import job is already active")
            session = self.sessions.get(import_id)
            if session.status not in {"previewed", "failed_retryable"}:
                raise ImportValidationError("IMPORT_SESSION_NOT_READY", "import session is not ready", details={"status": session.status})
            if session.expires_at is not None and session.expires_at <= datetime.now(UTC):
                self.sessions.mark_expired(import_id)
                raise ImportValidationError("IMPORT_PREVIEW_EXPIRED", "import preview session expired", details={"import_id": import_id})
            if session.file_sha256 and _file_sha256(session.source_path) != session.file_sha256:
                raise ImportValidationError("IMPORT_FILE_CHANGED", "import source file changed", details={"import_id": import_id})
            _ensure_apply_disk_space(self, session)
            if session.blocked:
                raise ImportValidationError("IMPORT_PREVIEW_BLOCKED", "import preview has blocking errors")
            self.sessions.mark_queued(import_id)
            job = self.jobs.create(import_id=import_id, total_rows=session.total_rows)
            try:
                await self.worker.enqueue(job.job_id)
            except (RuntimeError, OSError, ValueError, sqlite3.Error) as exc:
                self.sessions.mark_failed_retryable(import_id)
                await self.jobs.mark_failed(
                    job.job_id,
                    ImportIssue(code="IMPORT_RUNTIME_NOT_READY", message="import worker is not accepting jobs"),
                )
                raise ImportValidationError(
                    "IMPORT_RUNTIME_NOT_READY",
                    "crawler import worker is not accepting jobs",
                    details={"import_id": import_id},
                ) from exc
            return job

    async def submit_preview_job(self, import_id: str) -> ImportJob:
        async with self._apply_lock:
            # A1：preview 只与其它 preview job 互斥；不阻塞 apply（apply 只读同 gate 的 apply 分量）。
            if self.jobs.has_active(kind="preview"):
                raise ImportValidationError("IMPORT_IN_PROGRESS", "another import job is already active")
            session = self.sessions.get(import_id)
            if session.status not in {"uploaded", "failed_retryable"}:
                raise ImportValidationError("IMPORT_SESSION_NOT_READY", "import session is not ready", details={"status": session.status})
            if session.expires_at is not None and session.expires_at <= datetime.now(UTC):
                self.sessions.mark_expired(import_id)
                raise ImportValidationError("IMPORT_PREVIEW_EXPIRED", "import preview session expired", details={"import_id": import_id})
            self.sessions.mark_queued(import_id)
            job = self.jobs.create(import_id=import_id, total_rows=session.total_rows, kind="preview")
            try:
                await self.worker.enqueue(job.job_id)
            except (RuntimeError, OSError, ValueError, sqlite3.Error) as exc:
                self.sessions.mark_failed_retryable(import_id)
                await self.jobs.mark_failed(
                    job.job_id,
                    ImportIssue(code="IMPORT_RUNTIME_NOT_READY", message="import worker is not accepting jobs"),
                )
                raise ImportValidationError(
                    "IMPORT_RUNTIME_NOT_READY",
                    "crawler import worker is not accepting jobs",
                    details={"import_id": import_id},
                ) from exc
            return job

    async def _run_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        self.sessions.mark_running(job.import_id)
        runner = self._preview_runner if job.kind == "preview" else self._apply_runner
        try:
            result = await runner(self, job_id)
        except asyncio.CancelledError:
            self.sessions.mark_failed_retryable(job.import_id)
            await self.jobs.mark_failed(
                job_id,
                ImportIssue(code="IMPORT_SHUTDOWN_CANCELLED", message="import job cancelled during shutdown"),
            )
            raise
        except ImportValidationError as exc:
            self.sessions.mark_failed_retryable(job.import_id)
            await self.jobs.mark_failed(
                job_id,
                ImportIssue(code=exc.code, message=exc.message, row_number=exc.row_number, details=dict(exc.details or {})),
            )
        except (RuntimeError, OSError, ValueError, sqlite3.Error) as exc:
            self.sessions.mark_failed_retryable(job.import_id)
            await self.jobs.mark_failed(job_id, ImportIssue(code="IMPORT_JOB_FAILED", message=str(exc) or type(exc).__name__))
        else:
            if job.kind == "preview":
                self.sessions.mark_preview_succeeded(
                    job.import_id,
                    total_rows=getattr(result, "source_rows", None),
                    blocked=bool(getattr(result, "blocked", False)),
                    errors=list(getattr(result, "errors", None) or []),
                )
                await self.jobs.mark_preview_succeeded(job_id, result)
            else:
                self.sessions.mark_succeeded(job.import_id)
                await self.jobs.mark_succeeded(job_id, result)

    async def _mark_job_shutdown_cancelled(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        self.sessions.mark_failed_retryable(job.import_id)
        await self.jobs.mark_failed(
            job_id,
            ImportIssue(code="IMPORT_SHUTDOWN_CANCELLED", message="import job cancelled during shutdown"),
        )


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_expires_at(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        expires_at = value
    else:
        expires_at = datetime.fromisoformat(value)
    if expires_at.tzinfo is None:
        return expires_at.replace(tzinfo=UTC)
    return expires_at.astimezone(UTC)


def _file_sha256(path: Path | None) -> str:
    if path is None or not path.exists():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cleanup_session_files(session: ImportSession) -> None:
    for path in (session.staging_path, session.source_path):
        if path is not None:
            path.unlink(missing_ok=True)
            # WAL 库只读打开后会留下 -wal / -shm，主文件删了它们也没用了
            for suffix in _SQLITE_SIDECAR_SUFFIXES:
                Path(f"{path}{suffix}").unlink(missing_ok=True)


def _ensure_apply_disk_space(runtime: ImportRuntime, session: ImportSession) -> None:
    target_dir = Path(runtime.tmp_dir or (session.source_path.parent if session.source_path is not None else "."))
    public_db_path = Path(str(getattr(getattr(runtime, "pool", None), "public_db_path", "") or ""))
    public_db_bytes = _file_size(public_db_path)
    wal_bytes = _file_size(Path(f"{public_db_path}-wal")) if public_db_path else 0
    source_bytes = _file_size(session.source_path)
    required_bytes = source_bytes + public_db_bytes + wal_bytes + max(public_db_bytes, 64 * 1024 * 1024)
    usage = shutil.disk_usage(target_dir)
    if int(usage.free) < required_bytes:
        raise ImportValidationError(
            "IMPORT_DISK_SPACE_LOW",
            "not enough disk space for import",
            details={"required_bytes": required_bytes, "free_bytes": int(usage.free)},
        )


def _file_size(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return path.stat().st_size
    except OSError:
        return 0


async def _default_apply_runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
    from services.crawler.import_service import run_import_job

    return await run_import_job(runtime, job_id)


async def _default_preview_runner(runtime: ImportRuntime, job_id: str) -> ImportPreview:
    from services.crawler.import_service import run_preview_job

    return await run_preview_job(runtime, job_id)


async def build_crawler_import_runtime(app: Any, *, settings: Any, pool: Any | None = None) -> ImportRuntime:
    if pool is None:
        from crawler.runtime import ensure_pool

        pool = await ensure_pool(getattr(app, "state", None))
    configured_tmp = str(getattr(settings, "CRAWLER_IMPORT_TMP_DIR", "") or "").strip()
    tmp_dir = Path(configured_tmp) if configured_tmp else Path(pool.public_db_path).parent / "imports"
    max_bytes = int(getattr(settings, "NSFW_IMPORT_MAX_BYTES", 1024 * 1024 * 1024) or 1024 * 1024 * 1024)
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_dir, max_bytes=max_bytes)
    _cleanup_orphan_import_files(tmp_dir)
    await runtime.start()
    app.state.crawler_import = runtime
    return runtime


def _cleanup_orphan_import_files(tmp_dir: Path) -> None:
    if not tmp_dir.exists():
        return
    for path in tmp_dir.iterdir():
        if not path.is_file() or not path.name.startswith("imp_"):
            continue
        if path.name.endswith("-stage.db") or path.suffix.lower() in {".csv", ".db", ".sqlite", ".sqlite3"}:
            path.unlink(missing_ok=True)
        elif path.name.endswith(_SQLITE_SIDECAR_SUFFIXES):
            path.unlink(missing_ok=True)
