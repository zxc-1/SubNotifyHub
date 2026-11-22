from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from bootstrap import lifecycle_hooks
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.import_job_models import ImportApplyResult
from services.crawler.import_runtime import ImportRuntime, ImportSessionStore, build_crawler_import_runtime


@pytest.mark.asyncio
async def test_build_crawler_import_runtime_uses_public_db_parent_default_tmp_dir(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    app = FastAPI()
    settings = SimpleNamespace(NSFW_IMPORT_MAX_BYTES=12345)

    runtime = await build_crawler_import_runtime(app, settings=settings, pool=pool)

    assert runtime.pool is pool
    assert runtime.tmp_dir == Path(pool.public_db_path).parent / "imports"
    assert runtime.max_bytes == 12345
    assert app.state.crawler_import is runtime
    assert runtime.worker._runner is not None
    await runtime.shutdown()


@pytest.mark.asyncio
async def test_build_crawler_import_runtime_cleans_orphan_source_and_staging_files(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    tmp_dir = tmp_path / "imports"
    tmp_dir.mkdir()
    orphan_source = tmp_dir / "imp_orphan.csv"
    orphan_stage = tmp_dir / "imp_orphan-stage.db"
    backup_file = tmp_dir / "backups" / "backup-public.db"
    backup_file.parent.mkdir()
    orphan_source.write_text("source", encoding="utf-8")
    orphan_stage.write_text("stage", encoding="utf-8")
    backup_file.write_text("backup", encoding="utf-8")
    app = FastAPI()
    settings = SimpleNamespace(CRAWLER_IMPORT_TMP_DIR=str(tmp_dir), NSFW_IMPORT_MAX_BYTES=12345)

    runtime = await build_crawler_import_runtime(app, settings=settings, pool=pool)

    assert orphan_source.exists() is False
    assert orphan_stage.exists() is False
    assert backup_file.exists() is True
    await runtime.shutdown()


@pytest.mark.asyncio
async def test_build_crawler_import_runtime_cleans_orphan_sqlite_sidecars(tmp_path: Path) -> None:
    # 上传的 public.db 多是 WAL 库，只读打开会在旁边留下 -wal / -shm；主文件被清掉后它们也要一起清
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    tmp_dir = tmp_path / "imports"
    tmp_dir.mkdir()
    sidecars = [tmp_dir / "imp_orphan.db-wal", tmp_dir / "imp_orphan.db-shm", tmp_dir / "imp_gone.db-shm"]
    unrelated = tmp_dir / "notes.db-shm"
    for path in [*sidecars, unrelated]:
        path.write_bytes(b"")
    app = FastAPI()
    settings = SimpleNamespace(CRAWLER_IMPORT_TMP_DIR=str(tmp_dir), NSFW_IMPORT_MAX_BYTES=12345)

    runtime = await build_crawler_import_runtime(app, settings=settings, pool=pool)

    assert [path.name for path in sidecars if path.exists()] == []
    assert unrelated.exists() is True
    await runtime.shutdown()


def test_finished_import_session_removes_sqlite_sidecars_with_its_files(tmp_path: Path) -> None:
    source = tmp_path / "imp_done.db"
    staging = tmp_path / "imp_done-stage.db"
    files = [source, Path(f"{source}-wal"), Path(f"{source}-shm"), staging, Path(f"{staging}-wal"), Path(f"{staging}-shm")]
    for path in files:
        path.write_bytes(b"")
    sessions = ImportSessionStore()
    sessions.create_preview(import_id="imp_done", total_rows=1, source_path=source)
    sessions.mark_staging("imp_done", staging)

    sessions.mark_succeeded("imp_done")

    assert [path.name for path in files if path.exists()] == []


def test_lifecycle_hooks_start_and_stop_crawler_import_before_db_close() -> None:
    startup_names = [hook.name for hook in lifecycle_hooks.startup_hooks()]
    shutdown_names = [hook.name for hook in lifecycle_hooks.shutdown_hooks()]

    assert "crawler_import: startup" in startup_names
    assert startup_names.index("crawler_import: startup") < startup_names.index("services: start")
    assert "crawler_import: shutdown" in shutdown_names
    assert shutdown_names.index("crawler_import: shutdown") < shutdown_names.index("db_pools: close")


@pytest.mark.asyncio
async def test_shutdown_clears_process_global_crawler_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime

    closed: list[bool] = []

    class FakePool:
        async def close(self) -> None:
            closed.append(True)

    pool = FakePool()
    monkeypatch.setattr(crawler_runtime, "_GLOBAL_POOL", pool)
    app = FastAPI()
    app.state.crawler_db_pool = pool
    hook = next(hook for hook in lifecycle_hooks.shutdown_hooks() if hook.name == "crawler_db_pool: close")

    await hook.fn(app, SimpleNamespace())

    assert closed == [True]
    assert crawler_runtime._GLOBAL_POOL is None
    assert not hasattr(app.state, "crawler_db_pool")


def test_import_worker_module_exports_runtime_worker_class() -> None:
    from services.crawler.import_runtime import ImportWorker as RuntimeImportWorker
    from services.crawler.import_worker import ImportWorker

    assert ImportWorker is RuntimeImportWorker


@pytest.mark.asyncio
async def test_shutdown_cancels_running_import_job_and_marks_retryable() -> None:
    running = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
        await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=1)
        running.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        raise AssertionError("slow runner should be cancelled during shutdown")

    runtime = ImportRuntime(apply_runner=slow_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-running", total_rows=1)
    job = await runtime.submit_apply_job("imp-running", confirm=True)
    await asyncio.wait_for(running.wait(), timeout=1)

    shutdown_task = asyncio.create_task(runtime.shutdown())
    done, pending = await asyncio.wait({shutdown_task}, timeout=0.1)
    if pending:
        if runtime.worker._runner is not None:
            runtime.worker._runner.cancel()
            await asyncio.gather(runtime.worker._runner, return_exceptions=True)
        shutdown_task.cancel()
        await asyncio.gather(shutdown_task, return_exceptions=True)

    assert shutdown_task in done
    assert cancelled.is_set() is True
    failed = runtime.jobs.get(job.job_id)
    assert failed.status == "failed"
    assert failed.error is not None
    assert failed.error.code == "IMPORT_SHUTDOWN_CANCELLED"
    assert runtime.sessions.get("imp-running").status == "failed_retryable"
