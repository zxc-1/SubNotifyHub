"""Confirmed analysis and verified organization targets drive all STRM modes."""

from dataclasses import replace

import pytest

from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.library.analyzer import Analyzer
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.strm import StrmProfile
from services.media_workflows.strm.generator import StrmGenerator
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture
from tests.unit.media_workflows.test_strm_generator import scan, setup_library
from tests.unit.media_workflows.test_strm_writer import new_claim

strm_db = _strm_fixture  # noqa: F811


async def analyze(jobs, analyses, snapshot, title):
    context = CommandContext("admin:test", "admin_api", title, "trace", "native:test")
    receipt = await jobs.create(JobCommand("library.analyze", snapshot, title, {}, 1, "library:default", context))
    claim = await jobs.claim(title, jobs.clock(), 60_000)
    assert claim.job_id == receipt.job_id
    analysis_id = await Analyzer(analyses, MediaMatcher(None)).run(claim, snapshot, "raw")
    await jobs.finish(claim, "succeeded", {"analysis_id": analysis_id})
    rows = (await analyses.list_files(analysis_id))["items"]
    async with analyses.db.transaction() as tx:
        first = rows[0]
        await analyses.correct_one_in(
            tx,
            analysis_id,
            first["match_id"],
            first["revision"],
            decision="manual",
            canonical={"media_type": "movie", "tmdb_id": 32, "title": title, "year": 2024},
            episodes=[],
        )
        await analyses.confirm_in(tx, analysis_id, 2)
    return {"analysis_id": analysis_id, "revision": 2}, first["match_id"]


async def organized(strm_db, tmp_path):
    jobs, store, _, drive, grants, base, scanner = await setup_library(strm_db, tmp_path)
    analyses = AnalysisStore(base.db, jobs)
    generator = StrmGenerator(base.db, store, base.writer, grants, drive, analyses=analyses)
    profile = await store.create(
        StrmProfile(
            name="Organized",
            mode="organized",
            binding_id="binding",
            cloud_root_id="root",
            output_root=str(tmp_path / "organized"),
            filename_template="{title} ({year})",
            base_url="https://media.example.test",
        ),
    )
    return jobs, store, drive, scanner, analyses, generator, profile


@pytest.mark.asyncio
async def test_full_preview_repair_use_frozen_analysis_and_copy_target(strm_db, tmp_path, monkeypatch):
    monkeypatch.setattr("services.media_workflows.strm.generator._PAGE_SIZE", 1)
    jobs, store, drive, scanner, analyses, generator, profile = await organized(strm_db, tmp_path)
    source_snapshot = await scan(jobs, scanner)
    first, match_id = await analyze(jobs, analyses, source_snapshot, "Selected Movie")
    second, _ = await analyze(jobs, analyses, source_snapshot, "Other Analysis")
    drive.add(CloudEntry("binding", "target", "root", "Copied.mkv", False, 100, None, None, None))
    target = {"binding_id": "binding", "file_id": "target", "parent_id": "root", "name": "Copied.mkv", "size": 100, "sha1": None, "relative_path": "Copied.mkv"}
    target_snapshot = await scan(jobs, scanner, name="copied")
    async with analyses.db.transaction() as tx:
        await analyses.record_organization_in(tx, first["analysis_id"], match_id, "confirmed", target)
    mappings = await generator.mapping_snapshot(profile)
    actions, conflicts = await generator.preview(profile, target_snapshot, mappings, job_id="preview", analysis_ref=first)
    assert not conflicts
    assert len(actions) == 1 and actions[0].file_ref["file_id"] == "target"
    assert actions[0].after["relative_path"] == "Selected Movie (2024).strm"
    assert not (tmp_path / "organized").exists()
    claim = await new_claim(jobs, profile["profile_id"], "full")
    result = await generator.run(claim, profile["profile_id"], "full", target_snapshot, [], first)
    if result.get("error_code"):
        pytest.fail(str(result))
    await jobs.finish(claim, "succeeded", result)
    artifact = (await store.list_artifacts(profile_id=profile["profile_id"]))["items"][0]
    assert artifact["file_id"] == "target"
    assert ("binding", "file") in drive.entries
    assert (tmp_path / "organized" / "Selected Movie (2024).strm").is_file()
    incremental = await new_claim(jobs, profile["profile_id"], "copied-incremental")
    reused = await generator.run(incremental, profile["profile_id"], "incremental", None, [{"binding_id": "binding", "file_id": "target"}], first)
    assert reused["committed_artifacts"] == 1 and reused["changed"] == 0
    await jobs.finish(incremental, "succeeded", reused)
    repair = await new_claim(jobs, profile["profile_id"], "repair")
    wrong = await generator.run(repair, profile["profile_id"], "repair", None, [], second)
    assert wrong["error_code"] == "ANALYSIS_REVIEW_REQUIRED"
    assert not (tmp_path / "organized" / "Other Analysis (2024).strm").exists()
    await jobs.transition(repair, "waiting_review", wrong, code=wrong["error_code"])
    output = tmp_path / "organized" / "Selected Movie (2024).strm"
    output.unlink()
    fixed = await new_claim(jobs, profile["profile_id"], "repair-valid")
    repaired = await generator.run(fixed, profile["profile_id"], "repair", None, [], first)
    assert repaired["changed"] == 1 and output.is_file()


@pytest.mark.asyncio
async def test_new_file_and_invalidated_revision_stop_organized_generation(strm_db, tmp_path):
    jobs, _, drive, scanner, analyses, generator, profile = await organized(strm_db, tmp_path)
    old = await scan(jobs, scanner)
    current, match_id = await analyze(jobs, analyses, old, "Selected")
    drive.add(replace(drive.entries["binding", "file"], file_id="added", name="Added.mkv"))
    recent = await scan(jobs, scanner, name="new")
    claim = await new_claim(jobs, profile["profile_id"], "missing")
    result = await generator.run(claim, profile["profile_id"], "full", recent, [], current)
    assert result["error_code"] == "ANALYSIS_REVIEW_REQUIRED"
    assert not (tmp_path / "organized").exists()
    await jobs.transition(claim, "waiting_review", result, code=result["error_code"])
    async with analyses.db.transaction() as tx:
        await analyses.correct_one_in(tx, current["analysis_id"], match_id, 2, decision="review", canonical=None, episodes=[])
    claim = await new_claim(jobs, profile["profile_id"], "old-revision")
    result = await generator.run(claim, profile["profile_id"], "incremental", None, [{"binding_id": "binding", "file_id": "file"}], current)
    assert result["error_code"] == "ANALYSIS_REVIEW_REQUIRED"


@pytest.mark.asyncio
async def test_organized_cron_freezes_reference_and_preview_waits_for_confirmation(strm_db, tmp_path):
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.jobs.scheduler import ScheduleOccurrence
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.strm.cleanup import StrmCleanup

    jobs, store, drive, scanner, analyses, generator, profile = await organized(strm_db, tmp_path)
    db, _, database_path = strm_db
    plans = PlanStore(db)
    commands = StrmCommands(
        db,
        store,
        jobs,
        IdempotencyStore(db, MediaSecretVault.open(database_path)),
        plans,
        ScheduleStore(db),
        drive,
        (tmp_path,),
    )
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, generator.grants, drive), plans, OutboxStore(db))
    registry = JobRegistry()
    handlers.register(registry)

    async def scan_job(execution: JobExecution):
        output = await scanner.handle(execution)
        child = await commands.follow_scan(execution, output.result["snapshot_id"])
        return JobOutcome("succeeded", {**output.result, "child_job_id": child})

    registry.register("library.scan", scan_job)
    runner = JobRunner(jobs, registry, worker_id="organized", lease_ms=60_000, heartbeat_ms=1000)
    snapshot = await scan(jobs, scanner)
    matched, _ = await analyze(jobs, analyses, snapshot, "Cron Pin")
    other, _ = await analyze(jobs, analyses, snapshot, "Later Pin")
    ctx = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
    _, pending = await commands.trigger(ctx, "no-ref-preview", profile["profile_id"], {"snapshot_id": snapshot}, preview=True)
    assert await runner.run_once()
    job = await jobs.get(pending["job_id"])
    assert job["state"] == "waiting_review" and job["error"]["code"] == "ANALYSIS_REVIEW_REQUIRED"
    _, profile = await commands.update(ctx, "set-ref", profile["profile_id"], profile["revision"], {"analysis_ref": matched})
    occurrence = ScheduleOccurrence("schedule", "strm_profile", profile["profile_id"], 100, 1, 100, 1, ctx)
    async with db.transaction() as tx:
        parent = await commands.schedule_in(tx, occurrence)
    assert parent
    await commands.update(ctx, "change-ref", profile["profile_id"], profile["revision"], {"analysis_ref": other})
    assert await runner.run_once()
    child = (await jobs.get(parent))["result"]["child_job_id"]
    assert await runner.run_once()
    assert (await jobs.get(child))["state"] == "succeeded"
    assert (tmp_path / "organized" / "Cron Pin (2024).strm").exists()
    assert not (tmp_path / "organized" / "Later Pin (2024).strm").exists()


@pytest.mark.asyncio
async def test_organized_analysis_on_another_binding_never_reaches_drive(strm_db, tmp_path):
    jobs, _, drive, scanner, analyses, generator, profile = await organized(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    current, _ = await analyze(jobs, analyses, snapshot, "Own")
    db = analyses.db
    await db.execute("INSERT INTO mw_bindings VALUES ('other','pan115','other-principal','fixture',1,'verified',1,1)")
    await db.execute(
        """INSERT INTO mw_snapshots (snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms)
           SELECT 'foreign',job_id,'other',root_id,scope_json,state,created_at_ms FROM mw_snapshots WHERE snapshot_id=?""",
        (snapshot,),
    )
    await db.execute(
        """INSERT INTO mw_analyses (analysis_id,job_id,snapshot_id,state,revision,confirmed_revision,summary_json,created_at_ms)
           SELECT 'foreign',job_id,'foreign',state,revision,confirmed_revision,summary_json,created_at_ms
           FROM mw_analyses WHERE analysis_id=?""",
        (current["analysis_id"],),
    )
    drive.calls.clear()
    claim = await new_claim(jobs, profile["profile_id"], "wrong-binding")
    result = await generator.run(claim, profile["profile_id"], "full", snapshot, [], {"analysis_id": "foreign", "revision": 2})
    assert result["error_code"] == "ANALYSIS_REVIEW_REQUIRED"
    assert not drive.calls
    assert not (tmp_path / "organized").exists()
