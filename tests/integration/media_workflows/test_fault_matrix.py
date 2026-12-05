import errno
import os
import sqlite3
import stat
from contextlib import closing

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.jobs import JobCommand
from domain.media_workflows.models import CommandContext
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.strm import StrmProfile, StrmStore
from services.media_workflows.strm.writer import ArtifactWriter
from tests.unit.media_workflows.test_playback_grants import seed_library


def _job(kind, subject, key):
    context = CommandContext("admin:fixture", "admin_api", key, "trace", "native:fault-test")
    return JobCommand(kind, subject, key, {}, 1, "library:default", context)


@pytest.mark.asyncio
async def test_sqlite_writer_contention_does_not_publish_partial_transaction(tmp_path):
    path = tmp_path / "locked.db"
    await apply_migrations(path)
    db = await Db.open(path)
    committed = []
    try:
        await db.execute("PRAGMA busy_timeout=10")
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as external:
            external.execute("BEGIN IMMEDIATE")
            external.execute("UPDATE mw_runtime_control SET queue_paused=1 WHERE singleton=1")
            with pytest.raises(MediaWorkflowError) as error:
                async with db.transaction() as tx:
                    tx.on_commit(lambda: committed.append("blocked"))
                    await tx.execute("UPDATE mw_runtime_control SET scheduler_paused=1 WHERE singleton=1")
            assert error.value.code == "MEDIA_DB_BUSY" and error.value.retryable
            assert not committed
            assert tuple(await db.fetchone("SELECT queue_paused,scheduler_paused FROM mw_runtime_control")) == (0, 0)
            external.rollback()

        async with db.transaction() as tx:
            tx.on_commit(lambda: committed.append("applied"))
            await tx.execute("UPDATE mw_runtime_control SET scheduler_paused=1 WHERE singleton=1")
        assert committed == ["applied"]
        assert tuple(await db.fetchone("SELECT queue_paused,scheduler_paused FROM mw_runtime_control")) == (0, 1)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_worker_recovers_after_sqlite_write_lock_without_claiming_twice(tmp_path):
    path = tmp_path / "worker.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        await db.execute("PRAGMA busy_timeout=10")
        jobs = JobStore(db, clock=lambda: 1000)
        receipt = await jobs.create(_job("library.scan", "folder:0", "scan-once"))
        registry = JobRegistry()
        execution = []

        async def handle(job):
            execution.append(job.claim.job_id)

        registry.register("library.scan", handle)
        runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=30_000, heartbeat_ms=10_000)
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as external:
            external.execute("BEGIN IMMEDIATE")
            assert await runner.run_once() is False
            observed = await db.fetchone("SELECT state,lease_owner,attempt_no FROM mw_jobs WHERE job_id=?", (receipt.job_id,))
            assert tuple(observed) == ("queued", None, 1) and not execution
            external.rollback()
        assert await runner.run_once() is True
        assert await runner.run_once() is False
        assert execution == [receipt.job_id]
        assert (await jobs.get(receipt.job_id))["state"] == "succeeded"
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("replacement", [False, True], ids=["new-mapping", "existing-mapping"])
async def test_enospc_preserves_artifact_ownership_and_retry_reuses_intent(tmp_path, monkeypatch, replacement):
    db_path = tmp_path / "media.db"
    await apply_migrations(db_path)
    output = tmp_path / "output"
    output.mkdir()
    (output / "Handmade.strm").write_bytes(b"hand-edited")
    db = await Db.open(db_path)
    try:
        await seed_library(db)
        jobs = JobStore(db)
        store = StrmStore(db)
        profile = await store.create(
            StrmProfile(
                name="Movies",
                binding_id="binding",
                cloud_root_id="root",
                output_root=str(output),
                base_url="https://media.invalid",
            )
        )
        receipt = await jobs.create(_job("strm.generate", profile["profile_id"], "strm-once"))
        claim = await jobs.claim("writer", jobs.clock(), 60_000)
        assert claim.job_id == receipt.job_id
        writer = ArtifactWriter(db, jobs, (output,))
        destination = output / "Film.strm"
        if replacement:
            prior = await writer.write(claim, profile, "file", destination.name, b"prior-content")
        else:
            prior = None
        fsync = os.fsync

        def full_disk_on_file(descriptor):
            if stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return fsync(descriptor)

        with monkeypatch.context() as fault:
            fault.setattr(os, "fsync", full_disk_on_file)
            with pytest.raises(MediaWorkflowError) as error:
                await writer.write(claim, profile, "file", destination.name, b"new-content", operation_key="write-once")

        assert error.value.code == "STRM_MAPPING_PENDING" and error.value.retryable
        prepared = await writer.receipts.get("write-once")
        assert prepared["state"] == "dispatched" and not prepared["receipt"]
        artifact_id = prepared["intent"]["artifact_id"]
        row = await db.fetchone("SELECT state,operation_key FROM mw_artifacts WHERE artifact_id=?", (artifact_id,))
        if replacement:
            assert destination.read_bytes() == b"prior-content" and row["state"] == "committed"
            assert artifact_id == prior["artifact_id"] and row["operation_key"] != "write-once"
        else:
            assert not destination.exists() and tuple(row) == ("writing", "write-once")
        assert list(output.glob(".strm-*.tmp")) == []
    finally:
        await db.close()

    restarted = await Db.open(db_path)
    try:
        writer = ArtifactWriter(restarted, JobStore(restarted), (output,))
        result = await writer.write(claim, profile, "file", destination.name, b"new-content", operation_key="write-once")
        assert result["artifact_id"] == artifact_id
        assert destination.read_bytes() == b"new-content"
        assert (output / "Handmade.strm").read_bytes() == b"hand-edited"
        assert (await writer.receipts.get("write-once"))["state"] == "confirmed"
        assert (await StrmStore(restarted).list_artifacts())["total"] == 1
        assert not list(output.glob(".strm-*.tmp"))
    finally:
        await restarted.close()


@pytest.mark.asyncio
async def test_background_scheduler_and_outbox_resume_after_sqlite_contention(tmp_path, monkeypatch):
    import asyncio

    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.delivery import OutboxDispatcher
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.config import ConfigStore
    from services.media_workflows.stores.events import wall_time_ms
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "background.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    seed = await Db.open(path)
    output = tmp_path / "output"
    output.mkdir()
    due = wall_time_ms() // 60_000 * 60_000
    try:
        await seed_library(seed)
        profile = await StrmStore(seed).create(
            StrmProfile(
                name="Scheduled",
                binding_id="binding",
                cloud_root_id="root",
                output_root=str(output),
                base_url="https://media.invalid",
                enabled=False,
            )
        )
        async with seed.transaction() as tx:
            await ConfigStore(seed).update_in(tx, 1, {"scheduler_tick_seconds": 1}, "fixture")
            await tx.execute(
                """INSERT INTO mw_schedules(schedule_id,subject_type,subject_id,cron,timezone,enabled,next_run_at_ms)
                   VALUES('schedule','strm_profile',?,'* * * * *','UTC',1,?)""",
                (profile["profile_id"], due),
            )
    finally:
        await seed.close()

    start_ticks = asyncio.Event()
    scheduled = asyncio.Event()
    dispatched = asyncio.Event()

    def observe(original, signal):
        async def tick(*args, **kwargs):
            await start_ticks.wait()
            try:
                return await original(*args, **kwargs)
            except (sqlite3.OperationalError, MediaWorkflowError):
                signal.set()
                raise

        return tick

    monkeypatch.setattr(Scheduler, "tick", observe(Scheduler.tick, scheduled))
    monkeypatch.setattr(OutboxDispatcher, "run_once", observe(OutboxDispatcher.run_once, dispatched))
    app = build_test_app(path, enabled=True, background=True)
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        await runtime.db.execute("PRAGMA busy_timeout=10")
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as external:
            external.execute("BEGIN IMMEDIATE")
            start_ticks.set()
            async with asyncio.timeout(4):
                await asyncio.gather(scheduled.wait(), dispatched.wait())
            assert not runtime.scheduler_task.done()
            assert not runtime.delivery_task.done()
            assert (await runtime.db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE schedule_id='schedule'"))[0] == due
            external.rollback()

        async with runtime.db.transaction() as tx:
            event = await runtime.events.append_in(
                tx,
                "strm.changed",
                owner_key="library:default",
                context=CommandContext("system", "system", "lock-fixture", "trace", runtime.backend_instance_id),
                payload={"counts": {"changed": 1}},
            )
            event_id = await runtime.outbox.enqueue_in(
                tx,
                source_event_id=event["event_id"],
                owner_key="library:default",
                kind="notify",
                payload={"changed": 1},
            )
        async with asyncio.timeout(4):
            while True:
                row = await runtime.outbox.get(event_id, "library:default")
                next_run = (await runtime.db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE schedule_id='schedule'"))[0]
                if row["state"] == "skipped" and next_run > due:
                    break
                await asyncio.sleep(0.025)
        assert not runtime.scheduler_task.done() and not runtime.delivery_task.done()
