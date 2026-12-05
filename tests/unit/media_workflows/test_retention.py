import json
import subprocess
import sys

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore


@pytest.mark.asyncio
async def test_retention_digest_preserves_live_references_and_advances_cursor_watermark(tmp_path):
    from services.media_workflows.jobs.retention import RetentionService

    path = tmp_path / "media.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        context = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
        jobs = JobStore(db, clock=lambda: 1000)
        job = await jobs.create(JobCommand("library.scan", "binding", "scan", {}, 1, "library:default", context))
        claim = await jobs.claim("test", 1000, 5000)
        await jobs.finish(claim, "succeeded", {"snapshot_id": "old-snapshot"})
        await jobs.create(JobCommand("strm.generate", "profile", "generate", {"snapshot_id": "active-snapshot"}, 1, "library:default", context))

        async with db.transaction() as tx:
            await tx.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
                "VALUES ('binding','pan115','p','env','verified',0)"
            )
            for snapshot in ("old-snapshot", "active-snapshot"):
                await tx.execute(
                    """INSERT INTO mw_snapshots(snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms,finished_at_ms)
                       VALUES (?,?,'binding','0','{}','complete',1000,1000)""",
                    (snapshot, job.job_id),
                )

        retention = RetentionService(db, clock=lambda: 100 * 86_400_000)
        preview = await retention.preview()
        assert preview["counts"]["snapshots"] == 1
        assert preview["counts"]["events"] >= 1
        with pytest.raises(MediaWorkflowError) as conflict:
            await retention.apply("different-digest")
        assert conflict.value.code == "RETENTION_STALE"
        result = await retention.apply(preview["digest"])
        assert result["counts"] == preview["counts"]
        assert (await db.fetchone("SELECT snapshot_id FROM mw_snapshots"))[0] == "active-snapshot"
        assert (await db.fetchone("SELECT events_pruned_through_id FROM mw_runtime_control"))[0] > 0
        assert await db.fetchall("PRAGMA foreign_key_check") == []
        replay = await jobs.create(JobCommand("library.scan", "binding", "scan", {}, 1, "library:default", context))
        assert replay.job_id == job.job_id and not replay.created
    finally:
        await db.close()


def test_offline_maintenance_rejects_live_runtime_lock(tmp_path):
    from services.media_workflows.jobs.retention import offline_maintenance_guard, runtime_maintenance_guard

    path = tmp_path / "media.db"
    with runtime_maintenance_guard(path):
        with pytest.raises(MediaWorkflowError) as error, offline_maintenance_guard(path):
            pytest.fail("offline maintenance acquired a live database")
        assert error.value.code == "MEDIA_RUNTIME_ACTIVE"
    with offline_maintenance_guard(path):
        with pytest.raises(MediaWorkflowError), runtime_maintenance_guard(path):
            pytest.fail("runtime acquired a database under offline maintenance")


def test_retention_apply_cli_reports_missing_db_parent(tmp_path):
    missing = tmp_path / "missing"
    path = missing / "nested" / "runtime.db"
    result = subprocess.run(
        [sys.executable, "-m", "tools.media_workflows_maintenance", "retention-apply", "--db", str(path), "--digest", "0" * 64],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 1
    assert result.stderr == ""
    assert json.loads(result.stdout)["code"] == "MEDIA_SCHEMA_REQUIRED"
    assert not missing.exists()
