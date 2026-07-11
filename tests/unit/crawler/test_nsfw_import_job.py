from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import UploadFile

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.import_job_models import ImportApplyResult
from services.crawler.import_models import ImportPreview, ImportValidationError
from services.crawler.import_runtime import ImportRuntime
from services.crawler.import_service import create_import_staging, get_import_job, submit_apply_job, submit_preview_upload

pytestmark = pytest.mark.asyncio


async def _preview_via_job(request, upload: UploadFile) -> ImportPreview:
    """走 preview 后台 job 的完整路径：submit_preview_upload 入队 → worker 跑分类 → 取 job.preview。

    与生产同一 seam：preview 不再同步返回 ImportPreview，而是先建 uploaded session + 入队 preview job，
    worker 跑完把 ImportPreview 存进 job.preview。测试沿用旧的 `preview = await ...` 断言口径，
    只是取值来源从同步返回值换成 job 终态载荷（不弱化任何断言）。"""
    runtime: ImportRuntime = request.app.state.crawler_import
    job = await submit_preview_upload(request, upload)
    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    if done.status != "succeeded":
        raise AssertionError(f"preview job did not succeed: status={done.status} error={done.error}")
    assert done.preview is not None
    return done.preview


async def _successful_runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
    await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=1, total_rows=3)
    await runtime.jobs.mark_running(job_id, phase="backup", progress_rows=3, total_rows=3)
    await runtime.jobs.mark_running(job_id, phase="committing", progress_rows=3, total_rows=3)
    return ImportApplyResult(
        applied=True,
        import_id=runtime.jobs.get(job_id).import_id,
        source_rows=3,
        insert_rows=3,
        update_rows=0,
        skip_rows=0,
        stale_rows=0,
        conflict_rows=0,
        invalid_rows=0,
        duplicate_identity_rows=0,
        backup_id="backup-1",
        backup_name="backup-public.db",
        sources={"sehuatang": 3},
        warnings=[],
    )


async def test_apply_submit_returns_complete_queued_job_and_worker_succeeds() -> None:
    runtime = ImportRuntime(apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-1", total_rows=3)

    job = await runtime.submit_apply_job("imp-1", confirm=True)

    assert job.job_id.startswith("job_")
    assert job.import_id == "imp-1"
    assert job.status == "queued"
    assert job.phase is None
    assert job.progress_rows == 0
    assert job.total_rows == 3
    assert job.started_at is None
    assert job.finished_at is None
    assert job.result is None
    assert job.error is None

    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.phase == "done"
    assert done.result is not None
    assert done.result.backup_name == "backup-public.db"
    assert [entry.phase for entry in runtime.jobs.history(job.job_id)] == [None, "reading", "backup", "committing", "done"]

    await runtime.shutdown()


async def test_apply_gate_rejects_second_active_import() -> None:
    blocker = asyncio.Event()

    async def slow_runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
        await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=1)
        await blocker.wait()
        return ImportApplyResult(applied=True, import_id="imp-1", source_rows=1, backup_id="backup-1", backup_name="backup.db")

    runtime = ImportRuntime(apply_runner=slow_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-1", total_rows=1)
    runtime.sessions.create_preview(import_id="imp-2", total_rows=1)

    first = await runtime.submit_apply_job("imp-1", confirm=True)
    await asyncio.sleep(0)

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job("imp-2", confirm=True)

    assert first.status == "queued"
    assert excinfo.value.code == "IMPORT_IN_PROGRESS"
    blocker.set()
    await runtime.worker.join()
    await runtime.shutdown()


async def test_submit_apply_job_rolls_back_active_job_when_enqueue_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = ImportRuntime(apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-enqueue-fails", total_rows=1)

    async def _fail_enqueue(_job_id: str) -> None:
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(runtime.worker, "enqueue", _fail_enqueue)

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job("imp-enqueue-fails", confirm=True)

    assert excinfo.value.code == "IMPORT_RUNTIME_NOT_READY"
    assert runtime.jobs.has_active() is False
    assert runtime.sessions.get("imp-enqueue-fails").status == "failed_retryable"
    await runtime.shutdown()


async def test_worker_marks_session_running_while_apply_runner_executes() -> None:
    observed_statuses: list[str] = []

    async def _runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
        job = runtime.jobs.get(job_id)
        observed_statuses.append(runtime.sessions.get(job.import_id).status)
        return ImportApplyResult(applied=True, import_id=job.import_id, source_rows=1, backup_id="backup-1", backup_name="backup.db")

    runtime = ImportRuntime(apply_runner=_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-running-state", total_rows=1)

    job = await runtime.submit_apply_job("imp-running-state", confirm=True)
    await runtime.worker.join()

    assert observed_statuses == ["running"]
    assert runtime.jobs.get(job.job_id).status == "succeeded"
    await runtime.shutdown()


async def test_submit_apply_job_reports_runtime_not_ready() -> None:
    with pytest.raises(ImportValidationError) as excinfo:
        await submit_apply_job(None, "imp-1", confirm=True)

    assert excinfo.value.code == "IMPORT_RUNTIME_NOT_READY"


async def test_get_import_job_unknown_id_reports_not_found() -> None:
    runtime = ImportRuntime(apply_runner=_successful_runner)

    with pytest.raises(ImportValidationError) as excinfo:
        await get_import_job(runtime, "missing")

    assert excinfo.value.code == "IMPORT_JOB_NOT_FOUND"


async def test_worker_preserves_import_validation_error_code_and_details() -> None:
    async def invalid_runner(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
        await runtime.jobs.mark_running(job_id, phase="backup", progress_rows=0, total_rows=1)
        raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup invalid", details={"backup_id": "backup-1"})

    runtime = ImportRuntime(apply_runner=invalid_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-invalid", total_rows=1)

    job = await runtime.submit_apply_job("imp-invalid", confirm=True)
    await runtime.worker.join()

    failed = runtime.jobs.get(job.job_id)
    assert failed.status == "failed"
    assert failed.error is not None
    assert failed.error.code == "IMPORT_BACKUP_INVALID"
    assert failed.error.message == "backup invalid"
    assert failed.error.details == {"backup_id": "backup-1"}
    assert runtime.sessions.get("imp-invalid").status == "failed_retryable"
    await runtime.shutdown()


async def test_default_apply_runner_inserts_rows_creates_backup_and_updates_fts(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Unique Apply Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    session_before = runtime.sessions.get(preview.import_id)
    assert session_before.source_path is not None
    source_path = session_before.source_path

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.phase == "done"
    assert done.result is not None
    assert done.result.applied is True
    assert done.result.insert_rows == 1
    assert done.result.backup_id
    assert done.result.backup_name
    assert "/" not in done.result.backup_name
    article = await pool.fetchone("SELECT id, title, source, tid FROM public.article WHERE tid=$1", 3366044)
    assert article["title"] == "Unique Apply Title"
    fts = await pool.fetchone("SELECT COUNT(*) AS count FROM public.article_fts WHERE article_fts MATCH $1", "Unique")
    assert int(fts["count"]) == 1
    session = runtime.sessions.get(preview.import_id)
    assert session.staging_path is not None
    assert source_path.exists() is False
    assert session.staging_path.exists() is False
    assert (tmp_path / "imports" / "backups" / done.result.backup_name).exists()
    await runtime.shutdown()


async def test_default_apply_runner_reports_schema_mismatch_before_preview_when_public_tables_missing(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    source_path = tmp_path / "imports" / "legacy.csv"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(
        b"website,title,tid,magnet,detail_url,sub_type\n"
        b"sehuatang,Schema Missing,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
        b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    runtime.sessions.create_preview(
        import_id="imp-schema",
        total_rows=1,
        source_path=source_path,
        original_filename="legacy.csv",
        file_type="csv",
    )

    job = await runtime.submit_apply_job("imp-schema", confirm=True)
    await runtime.worker.join()

    failed = runtime.jobs.get(job.job_id)
    assert failed.status == "failed"
    assert failed.error is not None
    assert failed.error.code == "IMPORT_SCHEMA_MISMATCH"
    assert failed.error.details == {"missing_tables": ["article", "article_flags", "article_fts", "article_meta"]}
    assert runtime.sessions.get("imp-schema").status == "failed_retryable"
    await runtime.shutdown()


async def test_default_apply_runner_reports_backup_failed_with_stable_error_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Backup Failure,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)

    from services.crawler import import_service

    def _fail_backup(*args: object, **kwargs: object) -> tuple[str, str]:
        raise OSError("disk full")

    monkeypatch.setattr(import_service, "_backup_public_db", _fail_backup)

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    failed = runtime.jobs.get(job.job_id)
    assert failed.status == "failed"
    assert failed.error is not None
    assert failed.error.code == "IMPORT_BACKUP_FAILED"
    assert failed.error.details == {"import_id": preview.import_id}
    await runtime.shutdown()


async def test_default_apply_runner_passes_staging_iterable_without_materializing_source_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Streaming Apply,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)

    from services.crawler import import_service

    def _fake_create_import_staging(path: Path, rows: object) -> None:
        assert not isinstance(rows, list)
        consumed = list(rows)
        assert len(consumed) == 1
        Path(path).write_text("staging", encoding="utf-8")

    async def _fake_commit(_pool_arg: object, _staging_path: Path, **_kwargs: object) -> dict[str, int]:
        return {"insert_rows": 1, "update_rows": 0, "skip_rows": 0, "stale_rows": 0}

    monkeypatch.setattr(import_service, "create_import_staging", _fake_create_import_staging)
    monkeypatch.setattr(import_service, "_backup_public_db", lambda *args, **kwargs: ("backup-1", "backup.db"))
    monkeypatch.setattr(import_service, "_commit_staged_rows", _fake_commit)

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.insert_rows == 1
    await runtime.shutdown()


async def test_default_apply_runner_reports_duplicate_identity_rows_and_skips_business_write(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Duplicate Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
            b"sehuatang,Duplicate Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    assert preview.duplicate_identity_rows == 1

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.insert_rows == 1
    assert done.result.duplicate_identity_rows == 1
    count = await pool.fetchone("SELECT COUNT(*) AS count FROM public.article")
    assert int(count["count"]) == 1
    await runtime.shutdown()


async def test_default_apply_runner_fills_missing_existing_field_and_counts_update(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Title A', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Section', 'Category', NULL, 'ABC-001',
          '2026-01-02 03:04:05', '2026-01-03 03:04:05'
        )
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Title A,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    assert preview.update_rows == 1

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.update_rows == 1
    article = await pool.fetchone("SELECT sub_type FROM public.article WHERE tid=$1", 3366044)
    assert article["sub_type"] == "movie"
    await runtime.shutdown()


async def test_default_apply_runner_updates_newer_nonempty_fields(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Old Title', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Old Section', 'Old Category', 'movie', 'ABC-001',
          '2026-01-01 00:00:00', '2026-01-01 00:00:00'
        )
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,section,category,update_time,sub_type\n"
            b"sehuatang,New Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,New Section,New Category,2026-01-03 00:00:00,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    assert preview.update_rows == 1

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.update_rows == 1
    article = await pool.fetchone("SELECT title, section, category FROM public.article WHERE tid=$1", 3366044)
    assert dict(article) == {"title": "New Title", "section": "New Section", "category": "New Category"}
    await runtime.shutdown()


async def test_default_apply_runner_counts_stale_without_rolling_back_existing_field(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Current New Title', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Section', 'Category', 'movie', 'ABC-001',
          '2026-01-02 03:04:05', '2026-02-01 00:00:00'
        )
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type,update_time\n"
            b"sehuatang,Old Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie,2026-01-01 00:00:00\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    assert preview.stale_rows == 1

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.stale_rows == 1
    assert done.result.update_rows == 0
    article = await pool.fetchone("SELECT title FROM public.article WHERE tid=$1", 3366044)
    assert article["title"] == "Current New Title"
    await runtime.shutdown()


async def test_default_apply_runner_creates_missing_flags_without_overwriting_existing_article(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    article = await pool.fetchone(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Title A', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Section', 'Category', 'movie', 'ABC-001',
          '2026-01-02 03:04:05', '2026-01-03 03:04:05'
        )
        RETURNING id
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type,emby\n"
            b"sehuatang,Title A,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie,1\n"
        ),
    )

    preview = await _preview_via_job(request, upload)
    assert preview.skip_rows == 1
    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    flags = await pool.fetchone("SELECT emby, favorite, hidden, manual_status FROM public.article_flags WHERE article_id=$1", int(article["id"]))
    assert dict(flags) == {"emby": 1, "favorite": 0, "hidden": 0, "manual_status": None}
    await runtime.shutdown()


async def test_default_apply_runner_preserves_existing_flags_when_import_has_different_emby(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    article = await pool.fetchone(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Title A', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Section', 'Category', 'movie', 'ABC-001',
          '2026-01-02 03:04:05', '2026-01-03 03:04:05'
        )
        RETURNING id
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    await pool.execute(
        "INSERT INTO public.article_flags (article_id, emby, favorite, hidden, manual_status) VALUES ($1, 0, 1, 1, 'manual')",
        int(article["id"]),
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type,emby\n"
            b"sehuatang,Title A,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie,1\n"
        ),
    )

    preview = await _preview_via_job(request, upload)
    assert preview.skip_rows == 1
    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    flags = await pool.fetchone("SELECT emby, favorite, hidden, manual_status FROM public.article_flags WHERE article_id=$1", int(article["id"]))
    assert dict(flags) == {"emby": 0, "favorite": 1, "hidden": 1, "manual_status": "manual"}
    await runtime.shutdown()


async def test_default_apply_runner_merges_extra_csv_fields_into_existing_raw_without_identity_backfill(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    article = await pool.fetchone(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES (
          $1, 'sehuatang', 'Title A', '2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567', '["https://img/a.jpg"]',
          $2, 1024, 'Section', 'Category', 'movie', 'ABC-001',
          '2026-01-02 03:04:05', '2026-01-03 03:04:05'
        )
        RETURNING id
        """,
        3366044,
        "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    await pool.execute(
        "INSERT INTO public.article_meta (article_id, raw, updated_at) VALUES ($1, $2, '2026-01-03 03:04:05')",
        int(article["id"]),
        json.dumps({"keep": "yes"}, ensure_ascii=False),
    )
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type,studio\n"
            b"sehuatang,Title A,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie,Studio A\n"
        ),
    )

    preview = await _preview_via_job(request, upload)
    assert preview.update_rows == 1

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.update_rows == 1
    meta = await pool.fetchone("SELECT raw FROM public.article_meta WHERE article_id=$1", int(article["id"]))
    raw = json.loads(str(meta["raw"]))
    assert raw == {"keep": "yes", "studio": "Studio A"}
    await runtime.shutdown()


async def test_default_apply_runner_commits_from_staging_sql_without_python_row_matcher(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Staged SQL Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)

    from services.crawler import import_service

    async def _forbid_python_row_matcher(*args: object, **kwargs: object) -> list[int]:
        raise AssertionError("commit must use staging SQL join, not per-row Python matcher")

    monkeypatch.setattr(import_service, "_match_article_ids_raw", _forbid_python_row_matcher)

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.insert_rows == 1
    article = await pool.fetchone("SELECT title FROM public.article WHERE tid=$1", 3366044)
    assert article["title"] == "Staged SQL Title"
    await runtime.shutdown()


async def test_default_apply_runner_reports_incremental_committing_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真百分比契约：committing 阶段必须分批推进 progress_rows，而非 0→100 一次性跳变。

    根治点：大库 apply 是单条批量 SQL，SQLite 执行期间无法回调逐行进度，导致进度条卡在
    100%（total_rows==progress_rows）却继续跑。改为单事务内按 row_number 分批写入，批间
    mark_running 推进 progress。此测试用小 batch_size 造多批，断言 committing 期间观测到
    多个严格递增的 progress 快照。"""
    from services.crawler import import_service

    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))

    header = b"website,title,tid,magnet,detail_url,sub_type\n"
    lines = b"".join(
        b"sehuatang,Title %d,%d,magnet:?xt=urn:btih:%040x,https://www.sehuatang.org/forum.php?mod=viewthread&tid=%d,movie\n" % (i, 3366000 + i, i, 3366000 + i)
        for i in range(1, 26)
    )
    upload = UploadFile(filename="legacy.csv", file=BytesIO(header + lines))
    preview = await _preview_via_job(request, upload)
    assert preview.insert_rows == 25

    # 小 batch_size 强制多批，放大分批推进信号。
    monkeypatch.setattr(import_service, "_COMMIT_BATCH_SIZE", 5)

    committing_progress: list[int] = []
    original_mark_running = runtime.jobs.mark_running

    async def _spy_mark_running(job_id: str, *, phase, progress_rows, total_rows):
        if phase == "committing":
            committing_progress.append(progress_rows)
        return await original_mark_running(job_id, phase=phase, progress_rows=progress_rows, total_rows=total_rows)

    monkeypatch.setattr(runtime.jobs, "mark_running", _spy_mark_running)

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result.insert_rows == 25
    count = await pool.fetchone("SELECT COUNT(*) AS count FROM public.article")
    assert int(count["count"]) == 25
    # committing 至少出现多个进度快照，且严格单调递增，终值等于写入行数。
    assert len(committing_progress) >= 3, f"committing 未分批推进，快照={committing_progress}"
    assert committing_progress == sorted(committing_progress)
    assert committing_progress[-1] == 25
    assert committing_progress[0] < committing_progress[-1]
    await runtime.shutdown()


async def test_default_apply_runner_rolls_back_business_writes_on_cancelled_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Cancel Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)

    from services.crawler import import_service

    async def _cancel_during_meta_sql(*args: object, **kwargs: object) -> None:
        raise asyncio.CancelledError()

    monkeypatch.setattr(import_service, "_before_commit_meta_sql", _cancel_during_meta_sql, raising=False)

    job = await runtime.submit_apply_job(preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "failed"
    assert done.error is not None
    assert done.error.code == "IMPORT_SHUTDOWN_CANCELLED"
    count = await pool.fetchone("SELECT COUNT(*) AS count FROM public.article")
    assert int(count["count"]) == 0
    assert runtime.sessions.get(preview.import_id).status == "failed_retryable"
    await runtime.shutdown()


async def test_apply_rejects_blocked_preview_session_without_enqueuing_job(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"unknown,Blocked Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://example.invalid/detail,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    assert preview.blocked is True

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job(preview.import_id, confirm=True)

    assert excinfo.value.code == "IMPORT_PREVIEW_BLOCKED"
    assert runtime.jobs.has_active() is False
    await runtime.shutdown()


async def test_apply_rejects_expired_preview_session_without_enqueuing_job() -> None:
    runtime = ImportRuntime(apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(
        import_id="imp-expired",
        total_rows=1,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job("imp-expired", confirm=True)

    assert excinfo.value.code == "IMPORT_PREVIEW_EXPIRED"
    assert runtime.sessions.get("imp-expired").status == "expired"
    assert runtime.jobs.has_active() is False
    await runtime.shutdown()


async def test_apply_expired_preview_session_removes_temporary_files(tmp_path: Path) -> None:
    source_path = tmp_path / "imports" / "imp-expired.csv"
    staging_path = tmp_path / "imports" / "imp-expired-stage.db"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_text("legacy", encoding="utf-8")
    staging_path.write_text("staging", encoding="utf-8")
    runtime = ImportRuntime(apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(
        import_id="imp-expired",
        total_rows=1,
        source_path=source_path,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    runtime.sessions.mark_staging("imp-expired", staging_path)

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job("imp-expired", confirm=True)

    assert excinfo.value.code == "IMPORT_PREVIEW_EXPIRED"
    assert source_path.exists() is False
    assert staging_path.exists() is False
    assert runtime.sessions.get("imp-expired").status == "expired"
    assert runtime.jobs.has_active() is False
    await runtime.shutdown()


async def test_shutdown_removes_expired_retryable_session_files(tmp_path: Path) -> None:
    source_path = tmp_path / "imports" / "imp-expired-retry.csv"
    staging_path = tmp_path / "imports" / "imp-expired-retry-stage.db"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_text("legacy", encoding="utf-8")
    staging_path.write_text("staging", encoding="utf-8")
    runtime = ImportRuntime(apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(
        import_id="imp-expired-retry",
        total_rows=1,
        source_path=source_path,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    runtime.sessions.mark_staging("imp-expired-retry", staging_path)
    runtime.sessions.mark_failed_retryable("imp-expired-retry")

    await runtime.shutdown()

    assert source_path.exists() is False
    assert staging_path.exists() is False
    assert runtime.sessions.get("imp-expired-retry").status == "expired"


async def test_apply_rejects_changed_preview_file_without_enqueuing_job(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Original File,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    session = runtime.sessions.get(preview.import_id)
    assert session.source_path is not None
    session.source_path.write_bytes(
        b"website,title,tid,magnet,detail_url,sub_type\n"
        b"sehuatang,Changed File,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
        b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
    )

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job(preview.import_id, confirm=True)

    assert excinfo.value.code == "IMPORT_FILE_CHANGED"
    assert runtime.sessions.get(preview.import_id).status == "previewed"
    assert runtime.jobs.has_active() is False
    await runtime.shutdown()


async def test_apply_rejects_low_disk_space_without_enqueuing_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Low Disk Apply,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(total=1024, used=1023, free=1))

    with pytest.raises(ImportValidationError) as excinfo:
        await runtime.submit_apply_job(preview.import_id, confirm=True)

    assert excinfo.value.code == "IMPORT_DISK_SPACE_LOW"
    assert runtime.sessions.get(preview.import_id).status == "previewed"
    assert runtime.jobs.has_active() is False
    await runtime.shutdown()


async def test_file_based_staging_schema_is_attachable_and_indexes_tid_candidates(tmp_path: Path) -> None:
    staging_path = tmp_path / "import-stage.db"

    create_import_staging(
        staging_path,
        [
            {
                "row_number": 1,
                "source": "x1080x",
                "identity_canonical_detail_url": "https://x1080x.example/forum.php?mod=viewthread&tid=1040669",
                "stored_detail_url": "https://x1080x.example/forum.php?mod=viewthread&tid=1040669",
                "source_tid_candidates": [1040669, 10406690000],
                "payload_json": '{"title":"Title"}',
            }
        ],
    )

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("ATTACH DATABASE ? AS import_stage", (str(staging_path),))
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM import_stage.sqlite_master WHERE type='table' AND name IN ('rows','row_tid_candidates','row_issues')")
        }
        assert tables == {"rows", "row_tid_candidates", "row_issues"}
        row_columns = {row["name"]: row["type"].upper() for row in conn.execute("PRAGMA import_stage.table_info('rows')")}
        for column in (
            "legacy_tid",
            "magnet_hash",
            "incoming_version",
            "normalized_body_json",
            "meta_raw_json",
            "payload_fingerprint",
            "is_valid",
            "issue_code",
        ):
            assert column in row_columns
        tid_columns = {row["name"]: row["type"].upper() for row in conn.execute("PRAGMA import_stage.table_info('row_tid_candidates')")}
        assert tid_columns["source"] == "TEXT"
        assert tid_columns["tid_candidate"] == "INTEGER"
        indexes = {
            row["name"]
            for row in conn.execute(
                """
                SELECT name FROM import_stage.sqlite_master
                WHERE type='index'
                  AND name IN (
                    'idx_rows_source_identity',
                    'idx_stage_canonical_url',
                    'idx_stage_stored_url',
                    'idx_stage_tid',
                    'idx_stage_valid',
                    'idx_stage_payload'
                  )
                """
            )
        }
        assert indexes == {
            "idx_rows_source_identity",
            "idx_stage_canonical_url",
            "idx_stage_stored_url",
            "idx_stage_tid",
            "idx_stage_valid",
            "idx_stage_payload",
        }
        index_cols = [row["name"] for row in conn.execute("PRAGMA import_stage.index_info('idx_stage_tid')")]
        assert index_cols == ["source", "tid_candidate"]
        candidates = conn.execute("SELECT source, tid_candidate FROM import_stage.row_tid_candidates ORDER BY tid_candidate").fetchall()
        assert [(row["source"], row["tid_candidate"]) for row in candidates] == [("x1080x", 1040669), ("x1080x", 10406690000)]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Preview background job (phase 3): preview 也走后台 job + 同一轮询端点
# ---------------------------------------------------------------------------


async def _successful_preview_runner(runtime: ImportRuntime, job_id: str):
    """注入式 preview runner：模拟 reading 阶段推进 + 产出 ImportPreview 终态。"""
    from services.crawler.import_models import ImportPreview

    await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=2, total_rows=2)
    return ImportPreview(
        import_id=runtime.jobs.get(job_id).import_id,
        file_name="legacy.csv",
        file_type="csv",
        source_rows=2,
        total_rows=2,
        valid_rows=2,
        insert_rows=2,
    )


async def test_submit_preview_job_returns_queued_preview_kind_job_and_worker_produces_preview() -> None:
    runtime = ImportRuntime(preview_runner=_successful_preview_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-p1", total_rows=2, status="uploaded")

    job = await runtime.submit_preview_job("imp-p1")

    assert job.job_id.startswith("job_")
    assert job.import_id == "imp-p1"
    assert job.kind == "preview"
    assert job.status == "queued"
    assert job.phase is None
    assert job.result is None
    assert job.preview is None

    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    assert done.kind == "preview"
    assert done.status == "succeeded"
    assert done.preview is not None
    assert done.preview.insert_rows == 2
    # preview job 不产出 apply 结果
    assert done.result is None

    await runtime.shutdown()


async def test_active_preview_does_not_block_apply_submission() -> None:
    """决策点 A1：preview 只读，不占用 apply 门禁。preview 运行时 apply 仍可提交（单 worker 串行入队）。"""
    blocker = asyncio.Event()

    async def slow_preview(runtime: ImportRuntime, job_id: str):
        from services.crawler.import_models import ImportPreview

        await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=1)
        await blocker.wait()
        return ImportPreview(import_id=runtime.jobs.get(job_id).import_id, insert_rows=1)

    runtime = ImportRuntime(preview_runner=slow_preview, apply_runner=_successful_runner)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-a", total_rows=1, status="uploaded")
    runtime.sessions.create_preview(import_id="imp-b", total_rows=1)

    await runtime.submit_preview_job("imp-a")
    await asyncio.sleep(0)

    # A1：active preview 不阻塞 apply，apply 门禁只看 active apply。
    apply_job = await runtime.submit_apply_job("imp-b", confirm=True)
    assert apply_job.status == "queued"

    blocker.set()
    await runtime.worker.join()
    assert runtime.jobs.get(apply_job.job_id).status == "succeeded"
    await runtime.shutdown()


async def test_active_apply_does_not_block_preview_submission() -> None:
    """决策点 A1：apply 门禁只作用于 apply。apply 运行时 preview 仍可提交（串行入队）。"""
    blocker = asyncio.Event()

    async def slow_apply(runtime: ImportRuntime, job_id: str) -> ImportApplyResult:
        await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=1)
        await blocker.wait()
        return ImportApplyResult(applied=True, import_id=runtime.jobs.get(job_id).import_id, source_rows=1, backup_id="b", backup_name="b.db")

    async def quick_preview(runtime: ImportRuntime, job_id: str):
        from services.crawler.import_models import ImportPreview

        return ImportPreview(import_id=runtime.jobs.get(job_id).import_id, insert_rows=1)

    runtime = ImportRuntime(apply_runner=slow_apply, preview_runner=quick_preview)
    await runtime.start()
    runtime.sessions.create_preview(import_id="imp-apply", total_rows=1)
    runtime.sessions.create_preview(import_id="imp-preview", total_rows=1, status="uploaded")

    await runtime.submit_apply_job("imp-apply", confirm=True)
    await asyncio.sleep(0)

    # A1：active apply 不阻塞 preview 提交。
    preview_job = await runtime.submit_preview_job("imp-preview")
    assert preview_job.status == "queued"

    blocker.set()
    await runtime.worker.join()
    assert runtime.jobs.get(preview_job.job_id).status == "succeeded"
    await runtime.shutdown()


async def test_preview_job_reports_reading_then_analyzing_phase(tmp_path: Path) -> None:
    """phase：preview job 分类阶段用独立 analyzing phase 反馈进度（reading → analyzing → done）。"""
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Phase Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )

    job = await submit_preview_upload(request, upload)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded"
    phases = [entry.phase for entry in runtime.jobs.history(job.job_id)]
    assert "reading" in phases
    assert "analyzing" in phases
    assert phases.index("analyzing") > phases.index("reading")
    assert phases[-1] == "done"
    await runtime.shutdown()
