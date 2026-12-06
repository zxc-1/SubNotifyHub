import json
from dataclasses import asdict, replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, CommandContext, JobCommand
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive

_CONTEXT = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
_WRITES = {"mkdir", "rename", "move", "copy"}


class LostCopyResponse(FakeDrive):
    def __init__(self):
        super().__init__()
        self.lost = False
        self.hide_copy = False

    async def copy(self, *args):
        await super().copy(*args)
        if not self.lost:
            self.lost = self.hide_copy = True
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "copy reply lost")

    async def list_page(self, binding_id, parent_id, cursor, page_size):
        if self.hide_copy:
            raise MediaWorkflowError("UPSTREAM_ERROR", "directory listing temporarily unavailable")
        return await super().list_page(binding_id, parent_id, cursor, page_size)


async def _setup(path, drive):
    from services.media_workflows.stores.jobs import JobStore

    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive.add(CloudEntry("binding", "source", "0", "Source", True, 0, None, None, None))
    drive.add(CloudEntry("binding", "target", "0", "Target", True, 0, None, None, None))
    entry = CloudEntry("binding", "movie", "source", "Original.mkv", False, 1234, "sha1", None, None)
    drive.add(entry)
    db = await Db.open(path)
    jobs = JobStore(db)
    try:
        async with db.transaction() as tx:
            await tx.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
                "VALUES ('binding','pan115','principal','env','verified',0)"
            )
            analysis = await jobs.create_in(tx, JobCommand("library.analyze", "snapshot", "analysis", {}, 1, "library:default", _CONTEXT))
            await tx.execute("UPDATE mw_jobs SET state='succeeded' WHERE job_id=?", (analysis.job_id,))
            await tx.execute(
                """INSERT INTO mw_snapshots(snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms)
                    VALUES ('snapshot',?,'binding','source','{"recursive":true}','complete',0)""",
                (analysis.job_id,),
            )
            await tx.execute(
                """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1)
                    VALUES ('binding','movie','source','Original.mkv',0,1234,'sha1')"""
            )
            await tx.execute(
                """INSERT INTO mw_snapshot_entries(snapshot_id,binding_id,file_id,relative_path,metadata_json)
                    VALUES ('snapshot','binding','movie','Original.mkv',?)""",
                (json.dumps(asdict(entry)),),
            )
            await tx.execute(
                """INSERT INTO mw_analyses(analysis_id,job_id,snapshot_id,state,confirmed_revision,created_at_ms)
                    VALUES ('analysis',?,'snapshot','complete',1,0)""",
                (analysis.job_id,),
            )
            evidence = {"kind": "video", "original": {"title": "Original"}, "canonical": {"title": "Movie", "year": 2025}, "quality": {}}
            await tx.execute(
                """INSERT INTO mw_media_matches(match_id,analysis_id,binding_id,file_id,group_key,media_type,tmdb_id,evidence_json,confidence,decision)
                    VALUES ('match','analysis','binding','movie','movie:6','movie',6,?,1,'auto')""",
                (json.dumps(evidence),),
            )
    finally:
        await db.close()


async def _components(path, drive):
    from application.usecases.media_workflows.organization import OrganizationCommands
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.organizer import Organizer
    from services.media_workflows.library.planner import OrganizationPlanner
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.receipts import ReceiptStore

    db = await Db.open(path)
    jobs = JobStore(db)
    analyses, plans = AnalysisStore(db, jobs), PlanStore(db)
    requests = IdempotencyStore(db, MediaSecretVault.open(path))
    builder = OrganizationPlanner(analyses, plans, drive, jobs)
    organizer = Organizer(analyses, plans, drive, jobs, ReceiptStore(db, jobs))
    dispatcher = PlanDispatcher(plans, organize=organizer.execute_plan, organize_control=organizer.reconcile_plan)
    registry = JobRegistry()
    registry.register("plan.build", builder.handle)
    registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
    # 用的是真时钟：租约只给 1 秒的话，机器满载时进程停顿超过 1 秒、心跳来不及续，租约就过期，
    # 已派出的网盘操作结果算不确定，任务停在 reconciling。这些用例不测租约过期，租约放长，心跳照旧 100 ms
    runner = JobRunner(jobs, registry, worker_id="test", lease_ms=60_000, heartbeat_ms=100)
    return db, jobs, analyses, plans, runner, OrganizationCommands(analyses, jobs, requests), PlanCommands(plans, jobs, requests, dispatcher)


async def _preview(jobs, runner, commands, operation_mode="copy"):
    _, receipt = await commands.create(
        _CONTEXT,
        "preview",
        {
            "analysis_id": "analysis",
            "analysis_revision": 1,
            "selection": {"match_ids": ["match"]},
            "target_root_id": "target",
            "operation_mode": operation_mode,
            "rename": True,
            "naming": {},
        },
    )
    assert await runner.run_once()
    prepared = await jobs.get(receipt["job_id"])
    assert prepared["state"] == "succeeded", prepared
    return prepared["result"]["plan_id"]


@pytest.mark.asyncio
async def test_copy_recovers_lost_response_after_reopen_without_copying_twice(tmp_path):
    from services.media_workflows.stores.plans import PlanStore

    path = tmp_path / "copy.db"
    drive = LostCopyResponse()
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        plan_id = await _preview(jobs, runner, builder)
        assert not [call for call in drive.calls if call[0] in _WRITES]
        plan = await plans.get(plan_id)
        actions = (await plans.actions(plan_id))["items"]
        copy = next(action for action in actions if action["kind"] == "copy")
        assert copy["before"]["file_id"] == "movie" and copy["depends_on"]
        _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        assert (await jobs.get(received["job_id"]))["state"] == "reconciling"
    finally:
        await db.close()

    drive.hide_copy = False
    db, jobs, analyses, _, runner, _, _ = await _components(path, drive)
    try:
        assert await runner.run_once()
        assert await runner.run_once()
        done = await jobs.get(received["job_id"])
        assert done["state"] == "succeeded", done
        assert done["effects"] == {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
        assert [call[0] for call in drive.calls].count("copy") == 1
        assert (await PlanStore(db).get(plan_id))["state"] == "complete"
        match = (await analyses.freeze_selection("analysis", 1, {"match_ids": ["match"]}))[0]
        assert match["organization_state"] == "confirmed"
        target = match["organization_target"]
        assert target["file_id"] != "movie"
        assert [row["file_id"] for row in await analyses.inventory("binding", "movie", 6)] == [target["file_id"]]
        assert target["relative_path"] == "Movie (2025)/Movie (2025).mkv"
        assert (await drive.stat("binding", "movie")).name == "Original.mkv"
        assert (await drive.stat("binding", target["file_id"])).name == "Movie (2025).mkv"
        assert all(row["state"] == "confirmed" for row in await db.fetchall("SELECT state FROM mw_operation_receipts"))
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_changed_source_is_stale_before_dispatched_mutations(tmp_path):
    path = tmp_path / "stale.db"
    drive = FakeDrive()
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        plan_id = await _preview(jobs, runner, builder, operation_mode="move")
        plan = await plans.get(plan_id)
        drive.add(replace(drive.entries["binding", "movie"], name="Manually changed.mkv"))
        _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        result = await jobs.get(received["job_id"])
        assert result["error"]["code"] == "PLAN_STALE"
        assert not [call for call in drive.calls if call[0] in _WRITES]
    finally:
        await db.close()


_MOVIE = {"binding_id": "binding", "file_id": "movie", "parent_id": "source", "name": "Original.mkv", "is_dir": False, "size": 1234, "sha1": "sha1"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "intent", "held"),
    [
        (
            "move",
            {
                "operation": "move",
                "binding_id": "binding",
                "before": {**_MOVIE, "file_id": "other", "parent_id": "elsewhere"},
                "after": {**_MOVIE, "file_id": "other", "parent_id": "target", "name": "Other (2024).mkv"},
                "source_tree": [],
            },
            False,
        ),
        (
            "mkdir",
            {"operation": "mkdir", "binding_id": "binding", "before": None, "after": {"parent_id": "target", "name": "movie (2025)"}, "source_tree": []},
            True,
        ),
        ("delete", {"operation": "delete", "binding_id": "binding", "before": _MOVIE, "after": None, "source_tree": []}, True),
    ],
    ids=["elsewhere", "same-folder", "same-source"],
)
async def test_organizing_waits_only_for_unknown_outcomes_on_its_own_paths(tmp_path, kind, intent, held):
    from tests.media_workflows_support import unsettled_operation

    path = tmp_path / "held.db"
    drive = FakeDrive()
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        plan_id = await _preview(jobs, runner, builder, operation_mode="move")
        plan = await plans.get(plan_id)
        await unsettled_operation(db, jobs, kind, intent)
        _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        result = await jobs.get(received["job_id"])
        if held:
            assert (result["state"], result["error"]["code"]) == ("waiting_retry", "CLOUD_PATH_BUSY")
            assert not [call for call in drive.calls if call[0] in _WRITES]
        else:
            assert result["state"] == "succeeded", result
            assert (await drive.stat("binding", "movie")).name == "Movie (2025).mkv"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_org_preview_http_normalizes_legacy_selection_and_checks_scope(tmp_path):
    from types import SimpleNamespace

    import httpx
    from fastapi import FastAPI, HTTPException

    from admin.routes_base import get_admin_user
    from admin.routes_media_organization import router

    path = tmp_path / "api.db"
    drive = FakeDrive()
    await _setup(path, drive)
    db, jobs, _, _, runner, commands, _ = await _components(path, drive)
    try:
        app = FastAPI()
        app.state.media_workflows = SimpleNamespace(
            organization_commands=commands,
            require_ready=lambda: None,
            backend_instance_id="native:test",
        )

        def unauthorized():
            raise HTTPException(401)

        app.dependency_overrides[get_admin_user] = unauthorized
        app.include_router(router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = "/api/media/organization-plans"
            payload = {"analysis_id": "analysis", "analysis_revision": 1, "selected_match_ids": ["match"], "target_root_id": "0", "move": True}
            headers = {"Idempotency-Key": "preview"}
            assert (await client.post(url, json=payload, headers=headers)).status_code == 401
            app.dependency_overrides[get_admin_user] = lambda: "tester"
            conflicting = await client.post(url, json={**payload, "operation_mode": "copy"}, headers=headers)
            assert conflicting.status_code == 422
            response = await client.post(url, json=payload, headers=headers)
            assert response.status_code == 202
            assert response.json()["data"] == (await client.post(url, json=payload, headers=headers)).json()["data"]
            assert await runner.run_once()
            job = await jobs.get(response.json()["data"]["job_id"])
            assert job["state"] == "succeeded"
            assert not [call for call in drive.calls if call[0] in _WRITES]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_cancelled_copy_is_reconciled_without_renaming_or_moving(tmp_path):
    path = tmp_path / "cancel.db"
    drive = LostCopyResponse()
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        plan_id = await _preview(jobs, runner, builder)
        plan = await plans.get(plan_id)
        _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        current = await jobs.get(received["job_id"])
        await jobs.cancel(current["job_id"], current["revision"])
        drive.hide_copy = False
        assert await runner.run_once()
        assert (await jobs.get(current["job_id"]))["state"] == "cancelled"
        assert (await plans.get(plan_id))["state"] == "cancelled"
        assert [call[0] for call in drive.calls].count("copy") == 1
        assert not [call for call in drive.calls if call[0] in {"rename", "move"}]
        assert (await db.fetchone("SELECT state FROM mw_operation_receipts WHERE kind='copy'"))["state"] == "confirmed"
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("profile_mode", "run_mode"),
    (("raw", "full"), ("organized", "full"), ("raw", "incremental"), ("organized", "incremental"), ("raw", "old-plan"), ("raw", "repair")),
)
async def test_strm_excludes_cancelled_copy_in_owned_staging(tmp_path, profile_mode, run_mode):
    from services.media_workflows.library.analyzer import Analyzer
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.secrets import SecretsStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter
    from tests.unit.media_workflows.test_strm_generator import scan
    from tests.unit.media_workflows.test_strm_writer import new_claim

    path = tmp_path / "cancelled-copy.db"
    drive = LostCopyResponse()
    await _setup(path, drive)
    db, jobs, analyses, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        plan_id = await _preview(jobs, runner, builder)
        plan = await plans.get(plan_id)
        _, received = await confirmer.execute(_CONTEXT, "execute", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        job = await jobs.get(received["job_id"])
        assert job["state"] == "reconciling"
        await jobs.cancel(job["job_id"], job["revision"])
        drive.hide_copy = False
        assert await runner.run_once()
        assert (await jobs.get(job["job_id"]))["state"] == "cancelled"

        mkdir = await db.fetchall("SELECT intent_json,receipt_json FROM mw_operation_receipts WHERE kind='mkdir' AND state='confirmed'")
        directories = {json.loads(row["intent_json"])["staging"]: json.loads(row["receipt_json"])["entry"] for row in mkdir}
        stage, formal = directories[True], directories[False]
        (copy,) = [entry for entry in drive.entries.values() if entry.parent_id == stage["file_id"]]
        personal = "_mw_stage_" + "f" * 20
        drive.add(CloudEntry("binding", "personal", "target", personal, True, 0, None, None, None))
        drive.add(CloudEntry("binding", "family", "personal", "Family.mkv", False, 50, "f" * 40, None, None))
        drive.add(CloudEntry("binding", "published", formal["file_id"], "Published.mkv", False, 80, "e" * 40, None, None))

        snapshot = await scan(jobs, Scanner(LibraryStore(db, jobs), drive), "target", name="library-scan")
        analysis_ref = None
        if profile_mode == "organized":
            analyzed = await jobs.create(JobCommand("library.analyze", snapshot, "fresh-analysis", {}, 1, "library:default", _CONTEXT))
            claim = await jobs.claim("analyze", jobs.clock(), 60_000)
            assert claim.job_id == analyzed.job_id
            analysis_id = await Analyzer(analyses, MediaMatcher(None)).run(claim, snapshot, "raw")
            await jobs.finish(claim, "succeeded", {"analysis_id": analysis_id})
            matches = (await analyses.list_files(analysis_id))["items"]
            assert {row["file_id"] for row in matches} == {copy.file_id, "published", "family"}
            async with db.transaction() as tx:
                for index, row in enumerate(matches, 1):
                    updated = await analyses.correct_one_in(
                        tx,
                        analysis_id,
                        row["match_id"],
                        row["revision"],
                        decision="manual",
                        canonical={"media_type": "movie", "tmdb_id": index, "title": f"Movie {index}", "year": 2025},
                        episodes=[],
                    )
                    revision = updated["analysis_revision"]
                await analyses.confirm_in(tx, analysis_id, revision)
            analysis_ref = {"analysis_id": analysis_id, "revision": revision}

        store = StrmStore(db)
        output = tmp_path / "strm"
        profile = await store.create(
            StrmProfile(
                name="Library",
                binding_id="binding",
                cloud_root_id="target",
                output_root=str(output),
                base_url="https://media.test",
                mode=profile_mode,
                filename_template="{title} ({year})",
            )
        )
        grants = GrantService(db, SecretsStore(db, MediaSecretVault.open(path)))
        generator = StrmGenerator(db, store, ArtifactWriter(db, jobs, (tmp_path,), grants), grants, drive, analyses=analyses)
        staged_path = f"{stage['name']}/Original.strm"
        if run_mode == "old-plan":
            result = await _execute_saved_raw_strm_plan(path, jobs, plans, generator, profile, snapshot, copy.file_id, staged_path)
            assert result["state"] == "waiting_review" and result["error"]["code"] == "SOURCE_CHANGED", result
            assert result["result"]["committed_artifacts"] == 1
            assert not (output / staged_path).exists()
            assert (output / formal["name"] / "Published.strm").is_file()
            return
        if run_mode == "repair":
            old = await new_claim(jobs, profile["profile_id"], "legacy-strm")
            artifact = await generator.writer.write(old, profile, copy.file_id, staged_path)
            await jobs.finish(old, "succeeded", {})
            existing = output / staged_path
            original = existing.read_bytes()
            for attempt in ("keep-existing", "skip-repair"):
                claim = await new_claim(jobs, profile["profile_id"], attempt)
                result = await generator.run(claim, profile["profile_id"], "repair", None, [], artifact_id=artifact["artifact_id"])
                assert result.get("error_code") == "SOURCE_CHANGED" and result["committed_artifacts"] == 0, result
                assert (await store.get_artifact(artifact["artifact_id"]))["state"] == "committed"
                await jobs.transition(claim, "waiting_review", result, code=result["error_code"])
                if attempt == "keep-existing":
                    assert existing.read_bytes() == original
                    existing.unlink()
            assert not existing.exists()
            return
        claim = await new_claim(jobs, profile["profile_id"], "generate")
        refs = [{"binding_id": "binding", "file_id": file_id} for file_id in (copy.file_id, "published", "family")] if run_mode == "incremental" else []
        result = await generator.run(claim, profile["profile_id"], run_mode, snapshot if run_mode == "full" else None, refs, analysis_ref)
        assert result["committed_artifacts"] == 2 and result["conflicts"] == 0, result
        artifacts = (await store.list_artifacts(profile_id=profile["profile_id"]))["items"]
        assert {artifact["file_id"] for artifact in artifacts} == {"published", "family"}
        assert {file.parent.name for file in output.rglob("*.strm")} == {formal["name"], personal}
        assert (await drive.stat("binding", copy.file_id)).parent_id == stage["file_id"]
        if profile_mode == "organized":
            with pytest.raises(MediaWorkflowError) as exc:
                await generator.verify_organized_action(profile, analysis_ref, copy.file_id)
            assert exc.value.code == "ANALYSIS_REVIEW_REQUIRED"
    finally:
        await db.close()


async def _execute_saved_raw_strm_plan(path, jobs, plans, generator, profile, snapshot, staged_id, staged_path):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from application.usecases.media_workflows.strm import StrmHandlers
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import action

    db = generator.db
    build = await jobs.create(JobCommand("plan.build", profile["profile_id"], "old-preview", {}, 1, "library:default", _CONTEXT))
    claim = await jobs.claim("build-plan", jobs.clock(), 60_000)
    assert claim.job_id == build.job_id
    published = await generator.drive.stat("binding", "published")
    directory = await generator.drive.stat("binding", published.parent_id)
    actions = [
        action(build.job_id, 0, "write_strm", "binding", staged_id, {"artifact_id": None}, {"relative_path": staged_path}),
        action(build.job_id, 1, "write_strm", "binding", "published", {"artifact_id": None}, {"relative_path": f"{directory.name}/Published.strm"}),
    ]
    async with db.transaction() as tx:
        plan_id = await plans.create_in(
            tx, job_id=build.job_id, kind="strm", binding_id="binding", config_revision=1, inputs={"profile": profile}, actions=actions, snapshot_id=snapshot
        )
    await jobs.finish(claim, "succeeded", {"plan_id": plan_id})
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, generator.grants, generator.drive), plans, OutboxStore(db))
    dispatcher = PlanDispatcher(plans, strm=handlers.execute_plan, strm_control=handlers.control_plan)
    registry = JobRegistry()
    registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
    runner = JobRunner(jobs, registry, worker_id="strm", lease_ms=5_000, heartbeat_ms=100)
    commands = PlanCommands(plans, jobs, IdempotencyStore(db, MediaSecretVault.open(path)), dispatcher)
    plan = await plans.get(plan_id)
    _, receipt = await commands.execute(_CONTEXT, "saved-strm-plan", plan_id, expected_revision=1, digest=plan["digest"])
    assert await runner.run_once()
    return await jobs.get(receipt["job_id"])


@pytest.mark.asyncio
async def test_selected_subtitle_follows_verified_primary_and_others_stay_put(tmp_path):
    path = tmp_path / "subtitles.db"
    drive = FakeDrive()
    await _setup(path, drive)
    db, jobs, _, plans, runner, builder, confirmer = await _components(path, drive)
    try:
        for identity, name in (("sidecar", "Original.zh-Hans.ass"), ("unselected", "Original.en.srt")):
            entry = CloudEntry("binding", identity, "source", name, False, 12, None, None, None)
            drive.add(entry)
            evidence = {"kind": "subtitle", "companion_match_id": "match"}
            async with db.transaction() as tx:
                await tx.execute(
                    "INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size) VALUES('binding',?,'source',?,0,12)", (identity, name)
                )
                await tx.execute(
                    """INSERT INTO mw_snapshot_entries(snapshot_id,binding_id,file_id,relative_path,metadata_json)
                       VALUES ('snapshot','binding',?,?,?)""",
                    (identity, name, json.dumps(asdict(entry))),
                )
                await tx.execute(
                    """INSERT INTO mw_media_matches(match_id,analysis_id,binding_id,file_id,group_key,evidence_json,confidence,decision)
                       VALUES (?,'analysis','binding',?,'movie:6',?,1,'auto')""",
                    (identity, identity, json.dumps(evidence)),
                )
        _, receipt = await builder.create(
            _CONTEXT,
            "sidecar-preview",
            {
                "analysis_id": "analysis",
                "analysis_revision": 1,
                "selection": {"match_ids": ["match", "sidecar"]},
                "target_root_id": "target",
                "operation_mode": "move",
                "rename": True,
                "naming": {},
            },
        )
        assert await runner.run_once()
        plan_id = (await jobs.get(receipt["job_id"]))["result"]["plan_id"]
        saved = await plans.get(plan_id)
        assert not saved["conflicts"]
        actions = (await plans.actions(plan_id))["items"]
        assert any(action["file_ref"].get("file_id") == "sidecar" and action["depends_on"] for action in actions)
        _, accepted = await confirmer.execute(_CONTEXT, "sidecar-execute", plan_id, expected_revision=1, digest=saved["digest"])
        assert await runner.run_once()
        assert (await jobs.get(accepted["job_id"]))["state"] == "succeeded"
        updated = await drive.stat("binding", "sidecar")
        assert updated.name == "Movie (2025).zh-Hans.ass" and updated.parent_id == (await drive.stat("binding", "movie")).parent_id
        assert (await drive.stat("binding", "unselected")).parent_id == "source"
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["copy", "move"])
async def test_configured_organization_default_reaches_confirmed_plan_after_reopen(tmp_path, mode):
    import httpx

    from tests.media_workflows_support import build_test_app

    path = tmp_path / "defaults.db"
    drive = FakeDrive()
    await _setup(path, drive)
    drive.add(replace(drive.entries["binding", "target"], file_id="2"))
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    url = "/api/media/organization-plans"
    payload = {"analysis_id": "analysis", "analysis_revision": 1, "selected_match_ids": ["match"], "target_root_id": "2"}

    async def preview(client, key, data):
        response = await client.post(url, headers={"Idempotency-Key": key}, json=data)
        assert response.status_code == 202, response.text
        return response.json()["data"]

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        config = (await client.get("/api/media/config")).json()["data"]
        update = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "set-mode"},
            json={"expected_revision": config["revision"], "patch": {"organization": {"default_operation_mode": mode}}},
        )
        assert update.status_code == 200, update.text
        receipt = await preview(client, "default", payload)
        unchanged = await preview(client, "legacy-false", {**payload, "move": False})
        conflict = await client.post(url, headers={"Idempotency-Key": "legacy-false"}, json=payload)
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", conflict.text
        assert not [call for call in drive.calls if call[0] in _WRITES]

    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert await preview(client, "default", payload) == receipt
        runtime = app.state.media_workflows
        for _ in range(2):
            assert await runtime.run_once(runtime.jobs.clock())
        def_job = (await client.get(f"/api/media/jobs/{receipt['job_id']}")).json()["data"]
        explicit_job = (await client.get(f"/api/media/jobs/{unchanged['job_id']}")).json()["data"]
        assert def_job["state"] == explicit_job["state"] == "succeeded"
        default_plan = (await client.get(f"/api/media/plans/{def_job['result']['plan_id']}")).json()["data"]
        assert (await runtime.plans.get(default_plan["plan_id"]))["inputs"]["operation_mode"] == mode
        assert (await runtime.plans.get(explicit_job["result"]["plan_id"]))["inputs"]["operation_mode"] == "none"
        assert not [call for call in drive.calls if call[0] in _WRITES]

        config = (await client.get("/api/media/config")).json()["data"]
        next_mode = "move" if mode == "copy" else "copy"
        changed = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "change-default"},
            json={"expected_revision": config["revision"], "patch": {"organization": {"default_operation_mode": next_mode}}},
        )
        assert changed.status_code == 200, changed.text
        confirmed = await client.post(
            f"/api/media/plans/{default_plan['plan_id']}/execute",
            headers={"Idempotency-Key": "confirm-plan"},
            json={"expected_revision": default_plan["revision"], "digest": default_plan["digest"]},
        )
        assert confirmed.status_code == 202, confirmed.text
        assert await runtime.run_once(runtime.jobs.clock())
        job = (await client.get(f"/api/media/jobs/{confirmed.json()['data']['job_id']}")).json()["data"]
        assert job["state"] == "succeeded", job
        assert sum(call[0] == mode for call in drive.calls) == 1
        source_parent = (await drive.stat("binding", "movie")).parent_id
        assert (source_parent == "source") is (mode == "copy")
