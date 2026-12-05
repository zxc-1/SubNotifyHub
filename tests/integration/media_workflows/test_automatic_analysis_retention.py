"""Maintenance protects referenced evidence while reclaiming obsolete automatic scans."""

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.jobs.retention import RetentionService
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.receipts import ReceiptStore
from tests.integration.media_workflows.test_deep_workflow_parity import correct, start
from tests.media_workflows_support import advance_job
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_db

strm_db = _strm_db


@pytest.mark.asyncio
@pytest.mark.parametrize("protection", ["human", "active_input", "active_checkpoint", "unresolved", "plan", "profile"])
async def test_retention_keeps_evidence_referenced_after_preview(strm_db, protection):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    db, jobs = commands.db, commands.jobs
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    refs = []
    for number in range(4):
        run = await commands.run(actor, item["subscription_id"], item["revision"], f"retention-{number}")
        assert (await advance_job(runner, jobs, run.job_id, now=now))["state"] == "succeeded"
        refs.append(await db.fetchone("SELECT a.* FROM mw_analyses a JOIN mw_jobs j USING(job_id) WHERE j.parent_job_id=?", (run.job_id,)))
        now[0] += 6 * 60 * 60 * 1000
    first = refs[0]
    retention = RetentionService(db, clock=lambda: now[0] + 365 * 86_400_000)
    before = await retention.preview()
    assert before["counts"]["snapshots"] == 3
    context = CommandContext("admin:test", "admin_api", "reference", "reference-trace", "native:test")
    ref = {"analysis_id": first["analysis_id"], "revision": 1}
    if protection == "human":
        await correct(AnalysisStore(db, jobs), first["analysis_id"], 1)
    elif protection == "profile":
        from services.media_workflows.stores.strm import StrmProfile, StrmStore

        await StrmStore(db).create(
            StrmProfile(
                name="Retained",
                binding_id="binding",
                cloud_root_id="root",
                output_root=str(strm_db[2].parent / "strm"),
                base_url="https://media.example.test",
                analysis_ref=ref,
            )
        )
    else:
        job = await jobs.create(
            JobCommand("plan.build", "root", "reference", {"analysis_ref": ref} if protection == "active_input" else {}, 1, "library:default", context)
        )
        claim = await jobs.claim("reference", now[0], 60000)
        assert claim.job_id == job.job_id
        if protection == "active_checkpoint":
            await jobs.checkpoint(claim, "analysis", {"analysis_ref": ref})
        elif protection == "unresolved":
            receipts = ReceiptStore(db, jobs)
            async with db.transaction() as tx:
                await jobs.checkpoint_in(tx, claim, "write", {})
                await receipts.prepare_in(tx, "retained-write", job.job_id, "write", "test.write", {"analysis_ref": ref}, "digest")
            await receipts.mark_dispatched(claim, "retained-write")
            await jobs.transition(claim, "waiting_review")
        elif protection == "plan":
            async with db.transaction() as tx:
                await PlanStore(db).create_in(
                    tx,
                    job_id=job.job_id,
                    kind="organize",
                    binding_id="binding",
                    config_revision=1,
                    inputs={},
                    actions=(),
                    analysis_id=first["analysis_id"],
                    snapshot_id=first["snapshot_id"],
                )
            await jobs.finish(claim, "succeeded", {})
    with pytest.raises(MediaWorkflowError) as stale:
        await retention.apply(before["digest"])
    assert stale.value.code == "RETENTION_STALE"
    preview = await retention.preview()
    assert preview["counts"]["snapshots"] == 2
    await retention.apply(preview["digest"])
    assert await db.fetchone("SELECT 1 FROM mw_analyses WHERE analysis_id=?", (first["analysis_id"],))
    assert (await db.fetchone("SELECT count(*) FROM mw_episode_files"))[0] == 1
    assert await db.fetchall("PRAGMA foreign_key_check") == []
