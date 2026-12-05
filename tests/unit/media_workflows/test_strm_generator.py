from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture
from tests.unit.media_workflows.test_strm_writer import new_claim

strm_db = _strm_fixture  # noqa: F811


def test_raw_mode_keeps_relative_folders():
    from services.media_workflows.strm.generator import raw_relative_path

    assert raw_relative_path("Series/S01/A.S01E01.1080p.mkv") == "Series/S01/A.S01E01.1080p.strm"


async def setup_library(strm_db, tmp_path):
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    db, secrets, _ = strm_db
    jobs = JobStore(db)
    store = StrmStore(db)
    root = tmp_path / "strm"
    profile = await store.create(
        StrmProfile(name="Movies", binding_id="binding", cloud_root_id="root", output_root=str(root), base_url="https://media.example.test")
    )
    drive = FakeDrive()
    drive.add(CloudEntry("binding", "root", "0", "Library", True, 0, None, None, None))
    drive.add(CloudEntry("binding", "file", "root", "Film.mkv", False, 100, None, None, None))
    grants = GrantService(db, secrets)
    writer = ArtifactWriter(db, jobs, (tmp_path,), grants)
    generator = StrmGenerator(db, store, writer, grants, drive)
    return jobs, store, profile, drive, grants, generator, Scanner(LibraryStore(db, jobs), drive)


async def scan(jobs, scanner, root_id="root", *, name="scan", recursive=True):
    context = CommandContext("admin:test", "admin_api", name, "trace", "native:test")
    await jobs.create(JobCommand("library.scan", "binding", name, {}, 1, "library:default", context))
    claim = await jobs.claim(name, jobs.clock(), 60_000)
    snapshot = await scanner.run(claim, "binding", root_id, recursive)
    await jobs.transition(claim, "succeeded")
    return snapshot


async def write_counts(db, job_id):
    row = await db.fetchone(
        """SELECT json_extract(checkpoint_json,'$.verified_files'),json_extract(checkpoint_json,'$.committed_artifacts')
           FROM mw_job_steps WHERE job_id=? AND (step_key='write' OR step_key GLOB 'write.[0-9]*')
           ORDER BY ordinal DESC LIMIT 1""",
        (job_id,),
    )
    return tuple(row) if row else None


@pytest.mark.asyncio
async def test_complete_scan_runs_reopen_without_replacing_token(strm_db, tmp_path):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.stores.secrets import SecretsStore
    from services.media_workflows.stores.strm import StrmStore
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "first")
    assert (await generator.run(claim, profile["profile_id"], "full", snapshot, []))["changed"] == 1
    artifact = (await store.list_artifacts())["items"][0]
    output = Path(artifact["absolute_path"])
    before = output.read_bytes()
    query = parse_qs(urlsplit(before.decode()).query)
    await grants.validate(artifact["artifact_id"], query["grant"][0], query["token"][0])
    _, _, db_path = strm_db
    reopened = await Db.open(db_path)
    try:
        jobs = JobStore(reopened)
        grants = GrantService(reopened, SecretsStore(reopened, MediaSecretVault.open(db_path)))
        writer = ArtifactWriter(reopened, jobs, (tmp_path,), grants)
        generator = StrmGenerator(reopened, StrmStore(reopened), writer, grants, drive)
        claim = await new_claim(jobs, profile["profile_id"], "restarted")
        assert (await generator.run(claim, profile["profile_id"], "full", snapshot, []))["changed"] == 0
        assert await write_counts(reopened, claim.job_id) == (1, 1)
        assert before == output.read_bytes()
        assert (await store.list_artifacts())["total"] == 1
    finally:
        await reopened.close()


@pytest.mark.asyncio
async def test_nested_mappings_filter_after_picking_deepest_enabled_root(strm_db, tmp_path):
    from services.media_workflows.stores.strm import StrmProfile

    jobs, store, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    async with strm_db[0].transaction() as tx:
        settings = StrmProfile.model_validate({k: v for k, v in profile.items() if k in StrmProfile.model_fields})
        profile = await store.update(profile["profile_id"], settings.model_copy(update={"mapping_set_id": "set"}), profile["revision"], tx=tx)
    common = {"binding_id": "binding", "cloud_root_id": "nested", "base_url": "https://media.example.test", "mapping_set_id": "set"}
    nested = await store.create(StrmProfile(name="Nested", output_root=str(tmp_path / "nested"), min_file_size_bytes=100, **common))
    await store.create(StrmProfile(name="Disabled", output_root=str(tmp_path / "off"), enabled=False, **common))
    drive.add(CloudEntry("binding", "nested", "root", "Season", True, 0, None, None, None))
    drive.add(replace(drive.entries["binding", "file"], parent_id="nested"))
    drive.add(CloudEntry("binding", "sample", "nested", "Film.sample.mkv", False, 99, None, None, None))
    parent_snapshot = await scan(jobs, scanner)
    child_snapshot = await scan(jobs, scanner, "nested", name="nested_scan")
    parent_claim = await new_claim(jobs, profile["profile_id"], "parent")
    nested_claim = await new_claim(jobs, nested["profile_id"], "nested")
    assert (await generator.run(parent_claim, profile["profile_id"], "full", parent_snapshot, []))["changed"] == 0
    result = await generator.run(nested_claim, nested["profile_id"], "full", child_snapshot, [])
    assert result["changed"] == 1
    assert {path.name for path in (tmp_path / "nested").iterdir()} == {"Film.strm"}


@pytest.mark.asyncio
async def test_same_cloud_root_mappings_need_one_enabled_owner_in_full_and_incremental_runs(strm_db, tmp_path):
    from services.media_workflows.stores.strm import StrmProfile

    jobs, store, main, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    mapping = {"binding_id": "binding", "cloud_root_id": "root", "base_url": "https://media.example.test", "mapping_set_id": "legacy-task"}
    main_spec = StrmProfile(name="Movies", output_root=main["output_root"], **mapping)
    peer_spec = StrmProfile(name="Peer", output_root=str(tmp_path / "peer"), **mapping)
    async with strm_db[0].transaction() as tx:
        await store.update(main["profile_id"], main_spec, main["revision"], tx=tx)
    peer = await store.create(peer_spec)
    snapshot = await scan(jobs, scanner)
    ref = {"binding_id": "binding", "file_id": "file"}

    for mode, scope, refs in (("full", snapshot, []), ("incremental", None, [ref])):
        for profile in (main, peer):
            claim = await new_claim(jobs, profile["profile_id"], f"tied-{mode}-{profile['profile_id']}")
            counts = await generator.run(claim, profile["profile_id"], mode, scope, refs)
            assert counts["error_code"] == "STRM_MAPPING_AMBIGUOUS", counts
            assert counts["conflicts"] == 1 and counts["changed"] == 0
    assert (await store.list_artifacts())["total"] == 0
    assert not list(tmp_path.rglob("*.strm"))

    async with strm_db[0].transaction() as tx:
        await store.update(peer["profile_id"], peer_spec.model_copy(update={"enabled": False}), peer["revision"], tx=tx)
    claim = await new_claim(jobs, peer["profile_id"], "disabled")
    with pytest.raises(MediaWorkflowError) as exc:
        await generator.run(claim, peer["profile_id"], "full", snapshot, [])
    assert exc.value.code == "INVALID_STATE"

    claim = await new_claim(jobs, main["profile_id"], "full-after-disable")
    assert (await generator.run(claim, main["profile_id"], "full", snapshot, []))["changed"] == 1
    drive.add(CloudEntry("binding", "second", "root", "Sequel.mkv", False, 100, None, None, None))
    await scan(jobs, scanner, name="scan-new-file")
    claim = await new_claim(jobs, main["profile_id"], "incremental-after-disable")
    second_ref = {"binding_id": "binding", "file_id": "second"}
    counts = await generator.run(claim, main["profile_id"], "incremental", None, [ref, second_ref, ref, second_ref])
    assert (counts["verified_files"], counts["committed_artifacts"], counts["changed"]) == (2, 2, 1)
    assert await write_counts(strm_db[0], claim.job_id) == (2, 2)
    artifacts = (await store.list_artifacts())["items"]
    assert {(row["profile_id"], row["file_id"]) for row in artifacts} == {(main["profile_id"], "file"), (main["profile_id"], "second")}
    assert {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.strm")} == {"strm/Film.strm", "strm/Sequel.strm"}
    conflicting = await new_claim(jobs, main["profile_id"], "conflicting-duplicate")
    with pytest.raises(MediaWorkflowError) as error:
        await generator.run(conflicting, main["profile_id"], "incremental", None, [ref, {**ref, "size": 999}])
    assert error.value.code == "SOURCE_CHANGED"


@pytest.mark.asyncio
async def test_incremental_rejects_verified_file_outside_the_profile(strm_db, tmp_path):
    jobs, _, profile, drive, _, generator, _ = await setup_library(strm_db, tmp_path)
    drive.add(CloudEntry("binding", "outside", "0", "Outside", True, 0, None, None, None))
    drive.add(replace(drive.entries["binding", "file"], parent_id="outside"))
    claim = await new_claim(jobs, profile["profile_id"], "incremental")
    with pytest.raises(MediaWorkflowError) as err:
        await generator.run(claim, profile["profile_id"], "incremental", None, [{"binding_id": "binding", "file_id": "file"}])
    assert err.value.code == "SCAN_SCOPE_MISMATCH"
    assert not (tmp_path / "strm").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(("interrupted", "count"), [("file", 1), ("next", 2)])
async def test_mixed_reuse_and_new_artifact_survive_crash_before_progress_checkpoint(strm_db, tmp_path, monkeypatch, interrupted, count):
    jobs, _, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    first_snapshot = await scan(jobs, scanner)
    first = await new_claim(jobs, profile["profile_id"], "first")
    await jobs.finish(first, "succeeded", await generator.run(first, profile["profile_id"], "full", first_snapshot, []))
    drive.add(CloudEntry("binding", "next", "root", "Next.mkv", False, 120, None, None, None))
    next_snapshot = await scan(jobs, scanner, name="rescan")
    claim = await new_claim(jobs, profile["profile_id"], "next")
    write = generator.writer.write

    async def stop_after_commit(claim, profile, file_id, relative):
        artifact = await write(claim, profile, file_id, relative)
        assert artifact["changed"] == (file_id == "next")
        if file_id == interrupted:
            raise RuntimeError("process stopped after artifact confirmation")
        return artifact

    monkeypatch.setattr(generator.writer, "write", stop_after_commit)
    with pytest.raises(RuntimeError, match="after artifact confirmation"):
        await generator.run(claim, profile["profile_id"], "full", next_snapshot, [])
    reopened = await JobStore.open(strm_db[2])
    try:
        assert (await reopened.get(claim.job_id))["effects"] == {"verified_files": count, "committed_artifacts": count, "unknown_operations": 0}
    finally:
        await reopened.close()


@pytest.mark.asyncio
async def test_raw_repair_counts_local_artifact_separately_from_unverified_source(strm_db, tmp_path):
    db, _, _ = strm_db
    jobs, _, profile, _, _, generator, scanner = await setup_library(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "generate")
    await generator.run(claim, profile["profile_id"], "full", snapshot, [])
    await db.execute("UPDATE mw_cloud_files SET state='unknown' WHERE binding_id='binding' AND file_id='file'")
    output = tmp_path / "strm" / "Film.strm"
    output.unlink()
    repair = await new_claim(jobs, profile["profile_id"], "repair")
    result = await generator.run(repair, profile["profile_id"], "repair", None, [])
    assert output.is_file()
    assert (result["verified_files"], result["committed_artifacts"], result["changed"]) == (0, 1, 1)
    assert await write_counts(db, repair.job_id) == (0, 1)


@pytest.mark.asyncio
async def test_cleanup_requires_complete_scope_and_removal_evidence(strm_db, tmp_path):
    from services.media_workflows.strm.cleanup import StrmCleanup

    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "generated")
    await generator.run(claim, profile["profile_id"], "full", snapshot, [])
    artifact = (await store.list_artifacts())["items"][0]
    output = Path(artifact["absolute_path"])
    query = parse_qs(urlsplit(output.read_text()).query)
    drive.add(CloudEntry("binding", "outside", "0", "Other", True, 0, None, None, None))
    drive.add(replace(drive.entries["binding", "file"], parent_id="outside"))
    wrong = await scan(jobs, scanner, name="flat", recursive=False)
    cleanup = StrmCleanup(strm_db[0], generator.writer, grants, drive)
    with pytest.raises(MediaWorkflowError) as error:
        await cleanup.preview(profile, wrong, job_id="preview")
    assert error.value.code == "SCAN_SCOPE_MISMATCH"
    complete = await scan(jobs, scanner, name="complete")
    actions, diagnostics = await cleanup.preview(profile, complete, job_id="preview")
    assert not diagnostics and len(actions) == 1
    assert output.is_file()

    await cleanup.apply(claim, profile, actions[0].file_ref, actions[0].before, actions[0].after, actions[0].operation_key)
    assert not output.exists()
    assert ("binding", "file") in drive.entries
    assert (await store.get_artifact(artifact["artifact_id"]))["state"] == "revoked"
    with pytest.raises(MediaWorkflowError) as invalid:
        await grants.validate(artifact["artifact_id"], query["grant"][0], query["token"][0])
    assert invalid.value.code == "PLAYBACK_FORBIDDEN"


@pytest.mark.asyncio
async def test_profile_runs_freeze_configuration_and_create_one_change_event(strm_db, tmp_path):
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.stores.strm import StrmProfile
    from services.media_workflows.strm.cleanup import StrmCleanup

    db, _, path = strm_db
    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    commands = StrmCommands(db, store, jobs, IdempotencyStore(db, MediaSecretVault.open(path)), None, ScheduleStore(db), drive, (tmp_path,))
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, grants, drive), None, OutboxStore(db))
    registry = JobRegistry()
    handlers.register(registry)
    runner = JobRunner(jobs, registry, worker_id="runner", lease_ms=60_000, heartbeat_ms=1000)
    snapshot = await scan(jobs, scanner)
    ctx = CommandContext("admin:test", "admin_api", "r", "t", "native:test")
    _, profile = await commands.update(ctx, "update", profile["profile_id"], 1, {"postprocess": {"emby_refresh": True, "notify": True}})
    body = {"mode": "full", "snapshot_id": snapshot, "expected_revision": profile["revision"]}
    _, first = await commands.trigger(ctx, "first", profile["profile_id"], body)
    _, changed = await commands.update(ctx, "base", profile["profile_id"], profile["revision"], {"base_url": "https://new.example.test"})
    assert await runner.run_once()
    assert (await jobs.get(first["job_id"]))["state"] == "succeeded"
    output = tmp_path / "strm/Film.strm"
    assert output.read_text().startswith("https://media.example.test/")
    assert len(await db.fetchall("SELECT 1 FROM mw_job_events WHERE event_type='strm.changed'")) == 1
    assert len(await db.fetchall("SELECT 1 FROM mw_outbox")) == 2

    _, repair = await commands.trigger(ctx, "repair", profile["profile_id"], {"mode": "repair", "expected_revision": changed["revision"]})
    assert await runner.run_once()
    assert (await jobs.get(repair["job_id"]))["state"] == "succeeded"
    assert await write_counts(db, repair["job_id"]) == (1, 1)
    assert output.read_text().startswith("https://new.example.test/")
    assert len(await db.fetchall("SELECT 1 FROM mw_job_events WHERE event_type='strm.changed'")) == 2
    assert len(await db.fetchall("SELECT 1 FROM mw_outbox")) == 4

    artifact = (await store.list_artifacts())["items"][0]
    old = parse_qs(urlsplit(output.read_text()).query)
    _, rotate = await commands.rotate(ctx, "rotate", artifact["artifact_id"], artifact["revision"], grants)
    with pytest.raises(MediaWorkflowError, match="invalid"):
        await grants.validate(artifact["artifact_id"], old["grant"][0], old["token"][0])
    assert await runner.run_once()
    assert (await jobs.get(rotate["job_id"]))["state"] == "succeeded"
    assert await write_counts(db, rotate["job_id"]) == (1, 1)
    new = parse_qs(urlsplit(output.read_text()).query)
    assert new != old
    await grants.validate(artifact["artifact_id"], new["grant"][0], new["token"][0])
    with pytest.raises(MediaWorkflowError) as locked:
        await commands.update(ctx, "structural", profile["profile_id"], changed["revision"], {"filename_template": "{title}"})
    assert locked.value.code == "PROFILE_REQUIRES_NEW"
    assert set(StrmProfile.model_fields) <= set(changed)


@pytest.mark.asyncio
async def test_admin_preview_builds_a_plan_without_touching_output(strm_db, tmp_path, monkeypatch):
    from types import SimpleNamespace

    import httpx
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_media_plans import router as plans_router
    from admin.routes_media_strm import router
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.strm.cleanup import StrmCleanup

    db, _, path = strm_db
    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    plans = PlanStore(db)
    commands = StrmCommands(db, store, jobs, IdempotencyStore(db, MediaSecretVault.open(path)), plans, ScheduleStore(db), drive, (tmp_path,), grants=grants)
    registry = JobRegistry()
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, grants, drive), plans, OutboxStore(db))
    handlers.register(registry)
    dispatcher = PlanDispatcher(plans, strm=handlers.execute_plan, strm_control=handlers.control_plan)
    registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
    runner = JobRunner(jobs, registry, worker_id="runner", lease_ms=60_000, heartbeat_ms=1000)
    second = CloudEntry("binding", "second", "root", "Sequel.mkv", False, 100, None, None, None)
    drive.add(second)
    snapshot_id = await scan(jobs, scanner)
    before_writes = []
    write = generator.writer.write

    async def observe_write(claim, *args, **kwargs):
        before_writes.append(await write_counts(db, claim.job_id))
        return await write(claim, *args, **kwargs)

    monkeypatch.setattr(generator.writer, "write", observe_write)
    app = FastAPI()
    app.include_router(router)
    app.include_router(plans_router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(
        backend_instance_id="native:test",
        require_ready=lambda: None,
        strm_commands=commands,
        strm_store=store,
        plans=plans,
        plan_commands=PlanCommands(plans, jobs, commands.requests, dispatcher),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            f"/api/media/strm-profiles/{profile['profile_id']}/preview",
            json={"snapshot_id": snapshot_id},
            headers={"Idempotency-Key": "preview"},
        )
        assert response.status_code == 202, response.text
        assert await runner.run_once()
        job = await jobs.get(response.json()["data"]["job_id"])
        assert job["state"] == "succeeded"
        plan = await plans.get(job["result"]["plan_id"])
        rows = await plans.actions(plan["plan_id"])
        assert rows["items"][0]["after"]["relative_path"] == "Film.strm"
        assert not (tmp_path / "strm").exists()
        assert (await client.get("/api/media/artifacts")).json()["data"]["items"] == []
        drive.add(replace(second, size=200))
        await scan(jobs, scanner, name="source-changed")
        execution_url = f"/api/media/plans/{plan['plan_id']}/execute"
        execution_inputs = {"expected_revision": plan["revision"], "digest": plan["digest"]}
        applied = await client.post(execution_url, json=execution_inputs, headers={"Idempotency-Key": "apply"})
        assert applied.status_code == 202, applied.text
        assert await runner.run_once()
        execution_id = applied.json()["data"]["job_id"]
        partial = await jobs.get(execution_id)
        assert partial["state"] == "waiting_review" and partial["error"]["code"] == "SOURCE_CHANGED"
        partial_counts = await write_counts(db, execution_id)
        drive.add(second)
        await scan(jobs, scanner, name="source-restored")
        await jobs.resume(execution_id, partial["revision"], "Source identity restored")
        assert await runner.run_once()
        complete = await jobs.get(execution_id)
        assert complete["state"] == "succeeded"
        assert [(job["result"]["verified_files"], job["result"]["committed_artifacts"]) for job in (partial, complete)] == [(1, 1), (2, 2)]
        assert (partial_counts, await write_counts(db, execution_id)) == ((1, 1), (2, 2))
        assert before_writes == [(1, 0), (2, 1)]
        assert (await plans.get(plan["plan_id"]))["state"] == "complete"
        artifact = (await client.get("/api/media/artifacts")).json()["data"]["items"][0]
        assert artifact["playback"] == "configured"
        assert "token" not in artifact and "grant_id" not in artifact
        assert (tmp_path / "strm/Film.strm").exists()


@pytest.mark.asyncio
async def test_raw_plan_rechecks_moved_ancestor_before_publishing(strm_db, tmp_path):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.strm.cleanup import StrmCleanup

    db, _, path = strm_db
    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    plans = PlanStore(db)
    requests = IdempotencyStore(db, MediaSecretVault.open(path))
    commands = StrmCommands(db, store, jobs, requests, plans, ScheduleStore(db), drive, (tmp_path,), grants=grants)
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, grants, drive), plans, OutboxStore(db))
    dispatcher = PlanDispatcher(plans, strm=handlers.execute_plan, strm_control=handlers.control_plan)
    registry = JobRegistry()
    handlers.register(registry)
    registry.register("library.scan", scanner.handle)
    registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=60_000, heartbeat_ms=1000)
    context = CommandContext("admin:test", "admin_api", "test", "trace", "native:test")

    series = CloudEntry("binding", "series", "root", "Series", True, 0, None, None, None)
    drive.add(series)
    drive.add(CloudEntry("binding", "season", "series", "Season", True, 0, None, None, None))
    drive.add(CloudEntry("binding", "outside", "0", "Outside", True, 0, None, None, None))
    drive.add(replace(drive.entries["binding", "file"], parent_id="season"))
    snapshot = await scan(jobs, scanner)
    status, preview = await commands.trigger(context, "preview", profile["profile_id"], {"snapshot_id": snapshot}, preview=True)
    assert status == 202 and await runner.run_once()
    plan = await plans.get((await jobs.get(preview["job_id"]))["result"]["plan_id"])
    relative_path = "Series/Season/Film.strm"
    assert [item["after"]["relative_path"] for item in (await plans.actions(plan["plan_id"]))["items"]] == [relative_path]
    output = tmp_path / "strm" / relative_path

    moved = replace(series, parent_id="outside")
    drive.add(moved)
    drive.pages["binding", "outside", None] = DirectoryPage((moved,), "next", False)
    drive.pages["binding", "outside", "next"] = MediaWorkflowError("SCAN_INCOMPLETE", "missing page")
    scan_args = {"binding_id": "binding", "root_id": "outside", "recursive": True}
    partial_receipt = await jobs.create(JobCommand("library.scan", "outside", "after-move", scan_args, 1, "library:default", context))
    assert await runner.run_once()
    partial_id = (await jobs.get(partial_receipt.job_id))["result"]["snapshot_id"]
    assert (await scanner.store.get_snapshot(partial_id))["state"] == "incomplete"

    plan_commands = PlanCommands(plans, jobs, requests, dispatcher)
    execute_args = {"expected_revision": plan["revision"], "digest": plan["digest"]}
    status, receipt = await plan_commands.execute(context, "apply", plan["plan_id"], **execute_args)
    assert status == 202 and await runner.run_once()
    blocked = await jobs.get(receipt["job_id"])
    assert blocked["state"] == "waiting_review" and blocked["error"]["code"] == "SOURCE_CHANGED"
    assert await write_counts(db, receipt["job_id"]) == (0, 0)
    assert not output.exists() and (await store.list_artifacts())["items"] == []
    assert (await db.fetchone("SELECT count(*) FROM mw_playback_grants"))[0] == 0

    drive.add(series)
    await scan(jobs, scanner, name="restored")
    await jobs.resume(receipt["job_id"], blocked["revision"], "Original directory restored")
    assert await runner.run_once()
    assert (await jobs.get(receipt["job_id"]))["state"] == "succeeded"
    assert await write_counts(db, receipt["job_id"]) == (1, 1)
    published = output.read_bytes()

    assert await plan_commands.execute(context, "apply", plan["plan_id"], **execute_args) == (202, receipt)
    assert not await runner.run_once()
    assert output.read_bytes() == published
    assert len((await store.list_artifacts())["items"]) == 1
    assert (await db.fetchone("SELECT count(*) FROM mw_playback_grants"))[0] == 1


@pytest.mark.asyncio
async def test_older_complete_snapshot_cannot_move_artifact_back_after_incremental_rename(strm_db, tmp_path):
    jobs, store, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "full")
    await generator.run(claim, profile["profile_id"], "full", snapshot, [])
    output = Path((await store.list_artifacts())["items"][0]["absolute_path"])
    previous = output.read_bytes()
    drive.add(replace(drive.entries["binding", "file"], name="Film B.mkv"))
    new_claim_ = await new_claim(jobs, profile["profile_id"], "incremental")
    await generator.run(new_claim_, profile["profile_id"], "incremental", None, [{"binding_id": "binding", "file_id": "file"}])
    renamed = output.with_name("Film B.strm")
    assert renamed.read_bytes() == previous and not output.exists()
    subsequent = await new_claim(jobs, profile["profile_id"], "stale")
    result = await generator.run(subsequent, profile["profile_id"], "full", snapshot, [])
    assert result["changed"] == 0
    assert result["error_code"] == "SOURCE_CHANGED"
    assert (result["verified_files"], result["committed_artifacts"]) == (0, 0)
    assert await write_counts(strm_db[0], subsequent.job_id) == (0, 0)
    assert renamed.read_bytes() == previous and not output.exists()


@pytest.mark.asyncio
async def test_preview_excludes_contested_initial_basename(strm_db, tmp_path):
    jobs, _, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    drive.add(CloudEntry("binding", "second", "root", "Film.mp4", False, 100, None, None, None))
    snapshot = await scan(jobs, scanner)
    actions, conflicts = await generator.preview(profile, snapshot, await generator.mapping_snapshot(profile), job_id="preview")
    assert not actions
    assert {(conflict["file_id"], conflict["code"]) for conflict in conflicts} == {("file", "PATH_CONFLICT"), ("second", "PATH_CONFLICT")}
    assert not (tmp_path / "strm").exists()


@pytest.mark.asyncio
async def test_scheduled_profile_scans_before_creating_its_generation_child(strm_db, tmp_path):
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.strm.cleanup import StrmCleanup

    db, _, path = strm_db
    jobs, store, profile, drive, grants, generator, scanner = await setup_library(strm_db, tmp_path)
    plans, schedules = PlanStore(db), ScheduleStore(db)
    commands = StrmCommands(db, store, jobs, IdempotencyStore(db, MediaSecretVault.open(path)), plans, schedules, drive, (tmp_path,), grants=grants)
    registry = JobRegistry()
    StrmHandlers(generator, StrmCleanup(db, generator.writer, grants, drive), plans, OutboxStore(db)).register(registry, register_plan_build=False)
    runner = JobRunner(jobs, registry, worker_id="runner", lease_ms=60_000, heartbeat_ms=1000)

    async def handle_scan(execution):
        outcome = await scanner.handle(execution)
        if outcome.state == "succeeded":
            first = await commands.follow_scan(execution, outcome.result["snapshot_id"])
            assert first == await commands.follow_scan(execution, outcome.result["snapshot_id"])
        return outcome

    registry.register("library.scan", handle_scan)
    context = CommandContext("admin:test", "admin_api", "schedule", "trace", "native:test")
    await commands.update(context, "schedule", profile["profile_id"], 1, {"schedule": {"enabled": True, "cron": "* * * * *"}})
    scheduler = Scheduler(schedules, {"strm_profile": commands.schedule_in})
    stored = await db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE subject_id=?", (profile["profile_id"],))
    assert await scheduler.tick(stored[0]) == 1
    assert await scheduler.tick(stored[0]) == 0
    parent = await db.fetchone("SELECT job_id,kind FROM mw_jobs")
    assert parent["kind"] == "library.scan"
    assert not (tmp_path / "strm").exists()
    assert await runner.run_once()
    child = await db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='strm.generate' AND parent_job_id=?", (parent["job_id"],))
    assert child is not None
    assert not (tmp_path / "strm").exists()
    assert await runner.run_once()
    assert (await jobs.get(child["job_id"]))["state"] == "succeeded"
    assert (tmp_path / "strm" / "Film.strm").exists()
    assert len(await db.fetchall("SELECT 1 FROM mw_job_events WHERE event_type='strm.changed'")) == 1


@pytest.mark.asyncio
async def test_full_generation_reads_snapshot_files_in_bounded_pages(strm_db, tmp_path, monkeypatch):
    jobs, _, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    for ordinal in range(275):
        drive.add(CloudEntry("binding", f"sample-{ordinal}", "root", f"Sample-{ordinal}.txt", False, 100, None, None, None))
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "bounded")
    fetchall = generator.db.fetchall
    page_sizes = []
    progress = []
    reader = await Db.open(strm_db[2])

    async def observe(sql, *args):
        rows = await fetchall(sql, *args)
        if "FROM mw_snapshot_entries WHERE" in sql:
            page_sizes.append(len(rows))
            progress.append(await write_counts(reader, claim.job_id))
        return rows

    monkeypatch.setattr(generator.db, "fetchall", observe)
    try:
        result = await generator.run(claim, profile["profile_id"], "full", snapshot, [])
        assert await write_counts(reader, claim.job_id) == (276, 1)
    finally:
        await reader.close()
    assert result["verified_files"] == 276
    assert result["changed"] == 1
    assert page_sizes == [128, 128, 20, 0]
    assert progress[1:3] == [(128, 1), (256, 1)]
    events = await generator.db.fetchone("SELECT count(*) FROM mw_job_events WHERE job_id=? AND step_key LIKE 'write%'", (claim.job_id,))
    assert events[0] < 10


@pytest.mark.asyncio
async def test_adopted_strm_keeps_legacy_relative_path_in_full_generation(strm_db, tmp_path):
    from hashlib import sha256

    jobs, store, profile, drive, _, generator, scanner = await setup_library(strm_db, tmp_path)
    snapshot = await scan(jobs, scanner)
    claim = await new_claim(jobs, profile["profile_id"], "adopt")
    legacy = tmp_path / "strm/Old Naming.strm"
    legacy.parent.mkdir()
    legacy.write_bytes(b"legacy")
    artifact = await generator.writer.write(claim, profile, "file", legacy.name, adopt_digest=sha256(b"legacy").hexdigest())
    new = await new_claim(jobs, profile["profile_id"], "ordinary")
    result = await generator.run(new, profile["profile_id"], "full", snapshot, [])
    assert result["changed"] == 0
    assert legacy.exists() and not legacy.with_name("Film.strm").exists()
    assert (await store.get_artifact(artifact["artifact_id"]))["relative_path"] == legacy.name
