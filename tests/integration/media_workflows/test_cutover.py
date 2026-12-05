import contextlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio

from domain.media_workflows.models import CloudEntry, CommandContext
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.schedules import ScheduleStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.writer import ArtifactWriter
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job

_CONTEXT = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")


@pytest_asyncio.fixture
async def legacy_cutover(tmp_path):
    from application.usecases.media_workflows.imports import ImportCommands
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.library.legacy_adoption import LegacyAdoption
    from services.media_workflows.library.legacy_import import LegacyImportService

    root = tmp_path / "imported"
    root.mkdir()
    assignments = {"Film.strm": ("101", "pick-simple"), "Film Cloud.strm": ("102", "pick-legacy")}
    contents = {
        name: f"https://old.example/videoPlayUrl?fid={item[0]}&credential={item[1]}&legacyAccount=team\r\n".encode() for name, item in assignments.items()
    }
    for name, value in contents.items():
        (root / name).write_bytes(value)
    unknown = root / "Pasted.strm"
    unknown.write_bytes(b"https://unknown.example/videoPlayUrl?fid=101\n")
    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = FakeDrive()
    drive.add(CloudEntry("binding", "50", "0", "Movies", True, 0, None, None, None))
    for name, (file_id, pickcode) in assignments.items():
        drive.add(CloudEntry("binding", file_id, "50", f"{Path(name).stem}.mkv", False, 10, None, pickcode, None))

    db = await Db.open(path)
    try:
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','env','verified',0)"
        )
        jobs = JobStore(db)
        plans, schedule, strm = PlanStore(db), ScheduleStore(db), StrmStore(db)
        subscriptions, secrets, requests = SubscriptionStore(db), SecretsStore(db, vault), IdempotencyStore(db, vault)
        grants = GrantService(db, secrets)
        writer = ArtifactWriter(db, jobs, (tmp_path,), grants)
        imported_source = await secrets.put(
            {"url": "https://115.com/s/exampleref", "password": "placeholder"},
            purpose="share_access",
            owner_ref="library:default",
            created_at_ms=jobs.clock(),
        )
        imports = LegacyImportService(db, jobs, subscriptions, strm, schedule, allowed_roots=(tmp_path,), secrets=secrets)
        adoption = LegacyAdoption(imports, plans, writer, drive, grants, secrets, jobs)
        commands = ImportCommands(imports, jobs, requests, adoption=adoption)
        dispatcher = PlanDispatcher(plans, strm_adopt=adoption.execute_plan, strm_adopt_control=adoption.reconcile_plan)
        plan_commands = PlanCommands(plans, jobs, requests, dispatcher)
        registry = JobRegistry()
        registry.register("legacy.preview", imports.handle_preview)
        registry.register("legacy.import", imports.handle_commit)
        registry.register("plan.build", adoption.handle_preview)
        registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
        runner = JobRunner(jobs, registry, worker_id="test", lease_ms=5000, heartbeat_ms=100)
        body = {
            "source_instance_id": "old-engine",
            "binding_mapping": {"team": "binding"},
            "native_base_url": "https://native.example",
            "subscriptions": [{"id": "subscription", "media_type": "movie", "tmdb_id": 6, "title": "Film", "cloud_account_id": "team", "root_id": "50"}],
            "strm_profiles": [{"id": "old-profile", "name": "Movies", "cloud_account_id": "team", "root_id": "50", "output_root": str(root)}],
            "legacy_playback": {
                "base_url": "https://old.example",
                "account_id": "team",
                "query_parameters": {"file_id": "fid", "pickcode": "credential", "account": "legacyAccount"},
            },
            "secret_bindings": {"legacy-source": imported_source},
            "search_config": {"sources": ["pansou", "hdhive", "nullbr", "tg"]},
            "tg_channels": [{"channel_id": "old-channel", "access": "private", "enabled": True}],
            "legacy_artifacts": [{"relative_path": name, "binding_id": "binding", "file_id": identity[0]} for name, identity in assignments.items()],
        }
        body["subscriptions"][0]["manual_sources"] = [{"id": "source-one", "secret_ref": "legacy-source"}]
        _, preview = await commands.preview(_CONTEXT, "preview", body)
        assert await runner.run_once()
        import_id = preview["job_id"]
        record = await imports.get(import_id)
        _, commit = await commands.commit(_CONTEXT, "commit", import_id, expected_revision=record["revision"], digest=record["digest"])
        assert await runner.run_once()
        imported = await jobs.get(commit["job_id"])
        assert imported["state"] == "succeeded", imported
        mappings = (await imports.get(import_id))["mappings"]
        profile_id = next(row["local_id"] for row in mappings if row["entity_kind"] == "strm_profile")
        assert not (await strm.get(profile_id))["enabled"]
        assert (await db.fetchone("SELECT lifecycle FROM mw_subscriptions"))[0] == "paused"
        subscription_id = next(row["local_id"] for row in mappings if row["entity_kind"] == "subscription")
        item = await subscriptions.get(subscription_id, "library:default", private=True)
        assert len(item["manual_sources"]) == 1
        assert item["manual_sources"][0]["validation_state"] == "unchecked"
        assert item["manual_sources"][0]["secret_ref"] != imported_source
        config = (await imports.config.get())["values"]["search"]
        assert [(item["id"], item["enabled"]) for item in config["sources"]] == [
            ("pansou", False),
            ("re0", False),
            ("tg_public", False),
            ("tg_private", False),
        ]
        assert config["tg"]["channels"][0]["enabled"] is False
        _, replay = await commands.commit(_CONTEXT, "replay", import_id, expected_revision=record["revision"], digest=record["digest"])
        assert replay["job_id"] == commit["job_id"] and not replay["created"]
        assert (await db.fetchone("SELECT count(*) FROM mw_subscriptions"))[0] == 1

        async def build_plan(direction, paths, original=None, key=None, import_record=None):
            source = import_record or record
            _, queued = await commands.strm_plan(
                _CONTEXT,
                key or direction,
                source["import_id"],
                expected_revision=source["revision"],
                profile_id=profile_id,
                direction=direction,
                relative_paths=paths,
                original_plan_id=original,
            )
            assert await runner.run_once()
            job = await jobs.get(queued["job_id"])
            assert job["state"] == "succeeded", job
            return await plans.get(job["result"]["plan_id"])

        async def execute(plan):
            _, queued = await plan_commands.execute(_CONTEXT, plan["plan_id"], plan["plan_id"], expected_revision=plan["revision"], digest=plan["digest"])
            assert await runner.run_once()
            return await jobs.get(queued["job_id"])

        yield SimpleNamespace(
            root=root,
            contents=contents,
            unknown=unknown,
            db=db,
            drive=drive,
            plans=plans,
            adoption=adoption,
            writer=writer,
            build_plan=build_plan,
            execute=execute,
            jobs=jobs,
            runner=runner,
            grants=grants,
            plan_commands=plan_commands,
            import_commands=commands,
            imports=imports,
            import_body=body,
        )
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_legacy_cutover_adopts_original_names_and_rolls_back_exact_bytes(legacy_cutover):
    case = legacy_cutover
    db, plans, root, contents, unknown = case.db, case.plans, case.root, case.contents, case.unknown
    build_plan, execute = case.build_plan, case.execute
    mixed = await build_plan("adopt", [*contents, unknown.name], key="reject")
    assert mixed["conflicts"][0]["relative_path"] == unknown.name
    stale = await build_plan("adopt", ["Film.strm"], key="stale")
    (root / "Film.strm").write_bytes(b"https://unknown.example/replacement\n")
    assert (await execute(stale))["error"]["code"] == "PLAN_STALE"
    assert (root / "Film.strm").read_bytes() == b"https://unknown.example/replacement\n"
    (root / "Film.strm").write_bytes(contents["Film.strm"])
    plan = await build_plan("adopt", list(contents))
    assert all((root / name).read_bytes() == value for name, value in contents.items())
    done = await execute(plan)
    assert done["state"] == "succeeded", done
    for name in contents:
        parsed = urlsplit((root / name).read_text().strip())
        assert parsed.hostname == "native.example"
        assert "token" in parse_qs(parsed.query)
    assert unknown.read_bytes().startswith(b"https://unknown.example")
    assert (await db.fetchone("SELECT count(*) FROM mw_secrets WHERE purpose='legacy_strm_backup'"))[0] == 2

    repeat = await build_plan("adopt", list(contents), key="already-adopted")
    assert repeat["conflicts"] == [] and repeat["summary"]["counts_by_kind"] == {"skip": 2}
    receipts_before = (await db.fetchone("SELECT count(*) FROM mw_operation_receipts"))[0]
    repeated = await execute(repeat)
    assert repeated["state"] == "succeeded"
    assert (repeated["result"]["completed"], repeated["result"]["skipped"]) == (0, 2)
    assert {a["state"] for a in (await plans.actions(repeat["plan_id"]))["items"]} == {"skipped"}
    assert (await db.fetchone("SELECT count(*) FROM mw_operation_receipts"))[0] == receipts_before

    changed = await build_plan("adopt", ["Film.strm"], key="skip-before-edit")
    checked_path = root / "Film.strm"
    original = checked_path.read_bytes()
    checked_path.write_bytes(b"user edit\n")
    changed_job = await execute(changed)
    assert changed_job["state"] == "failed" and changed_job["error"]["code"] == "PLAN_STALE"
    assert checked_path.read_bytes() == b"user edit\n"
    checked_path.write_bytes(original)

    rollback = await build_plan("rollback", list(contents), plan["plan_id"])
    moved = root / "Film.strm"
    parked = root / "Film.moved"
    moved.rename(parked)
    native_bytes = parked.read_bytes()
    result = await execute(rollback)
    assert not moved.exists(), "rollback recreated a path the owner moved after preview"
    assert parked.read_bytes() == native_bytes
    assert result["state"] == "partial_success"
    assert result["result"]["errors"] == [{"relative_path": "Film.strm", "code": "PATH_CONFLICT"}]
    assert (root / "Film Cloud.strm").read_bytes() == contents["Film Cloud.strm"]
    assert (await db.fetchone("SELECT count(*) FROM mw_playback_grants WHERE revoked_at_ms IS NULL"))[0] == 1

    parked.rename(moved)
    retry = await build_plan("rollback", list(contents), plan["plan_id"], key="rollback-returned-file")
    assert retry["conflicts"] == [] and retry["summary"]["counts_by_kind"] == {"adopt_strm": 1, "skip": 1}
    retried = await execute(retry)
    assert retried["state"] == "succeeded" and (retried["result"]["completed"], retried["result"]["skipped"]) == (1, 1)
    assert all((root / name).read_bytes() == value for name, value in contents.items())
    assert (await db.fetchone("SELECT count(*) FROM mw_playback_grants WHERE revoked_at_ms IS NULL"))[0] == 0
    assert (await db.fetchone("SELECT count(*) FROM mw_artifacts WHERE state='revoked'"))[0] == 2


def _replace_with_same_bytes(path):
    previous = path.with_suffix(".parked")
    path.rename(previous)
    path.write_bytes(previous.read_bytes())
    assert path.stat().st_ino != previous.stat().st_ino
    return previous


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["after_preview", "after_backup", "old_preview"])
async def test_legacy_adoption_requires_frozen_file_identity(legacy_cutover, monkeypatch, phase):
    case = legacy_cutover
    name = "Film.strm"
    path = case.root / name
    if phase == "old_preview":
        original = case.adoption._adopt_before

        async def old_before(*args, **kwargs):
            before, reference = await original(*args, **kwargs)
            before.pop("file_identity", None)
            return before, reference

        monkeypatch.setattr(case.adoption, "_adopt_before", old_before)
    plan = await case.build_plan("adopt", [name])
    if phase == "after_preview":
        _replace_with_same_bytes(path)
    elif phase == "after_backup":
        original_write = case.writer.write

        async def replace_before_reserving(*args, **kwargs):
            _replace_with_same_bytes(path)
            return await original_write(*args, **kwargs)

        monkeypatch.setattr(case.writer, "write", replace_before_reserving)
    result = await case.execute(plan)
    assert result["state"] == "failed"
    assert result["error"]["code"] == ("PLAN_STALE" if phase == "old_preview" else "PATH_CONFLICT")
    assert path.read_bytes() == case.contents[name]
    assert not await case.db.fetchall("SELECT 1 FROM mw_playback_grants")


@pytest.mark.asyncio
@pytest.mark.parametrize("direction,change", [("adopt", "local"), ("adopt", "cloud"), ("adopt", "grant"), ("rollback", "local")])
async def test_repeated_cutover_checks_the_original_owner_before_skipping(legacy_cutover, direction, change):
    case = legacy_cutover
    name = "Film.strm"
    path = case.root / name
    adopted = await case.build_plan("adopt", [name])
    assert (await case.execute(adopted))["state"] == "succeeded"
    original = adopted["plan_id"] if direction == "rollback" else None
    if original:
        rolled = await case.build_plan("rollback", [name], original)
        assert (await case.execute(rolled))["state"] == "succeeded"
    repeat = await case.build_plan(direction, [name], original, key="repeat")
    assert repeat["summary"]["counts_by_kind"] == {"skip": 1}
    if direction == "adopt":
        (skipped,) = (await case.plans.actions(repeat["plan_id"]))["items"]
        assert skipped["before"]["plan_id"] == adopted["plan_id"]
    original_bytes = path.read_bytes()
    if change == "local":
        _replace_with_same_bytes(path)
    elif change == "cloud":
        owned = case.drive.entries["binding", "101"]
        case.drive.entries["binding", "101"] = replace(owned, parent_id="0")
    else:
        artifact_id = (await case.db.fetchone("SELECT artifact_id FROM mw_artifacts WHERE file_id='101'"))[0]
        await case.grants.revoke(artifact_id)
    code = {"local": "PATH_CONFLICT", "cloud": "LEGACY_ARTIFACT_UNPROVEN", "grant": "PLAYBACK_FORBIDDEN"}[change]
    result = await case.execute(repeat)
    assert result["state"] == "failed" and result["error"]["code"] == code
    again = await case.build_plan(direction, [name], original, key="recheck")
    assert again["conflicts"] == [{"relative_path": name, "code": code}]
    assert not again["summary"]["total_actions"] and path.read_bytes() == original_bytes


@pytest.mark.asyncio
async def test_two_complete_takeovers_require_the_exact_rolled_back_artifact(legacy_cutover):
    from domain.media_workflows.errors import MediaWorkflowError

    case = legacy_cutover
    name = "Film.strm"
    path = case.root / name
    first = await case.build_plan("adopt", [name])
    assert (await case.execute(first))["state"] == "succeeded"
    first_url = urlsplit(path.read_text().strip())
    initial = parse_qs(first_url.query)
    artifact_id = first_url.path.rsplit("/", 1)[-1]
    undo = await case.build_plan("rollback", [name], first["plan_id"])
    assert (await case.execute(undo))["state"] == "succeeded"
    parked = _replace_with_same_bytes(path)
    unowned = await case.build_plan("adopt", [name], key="foreign-local")
    assert unowned["conflicts"] == [{"relative_path": name, "code": "PATH_CONFLICT"}]
    path.unlink()
    parked.rename(path)
    _, preview = await case.import_commands.preview(_CONTEXT, "another-import", case.import_body)
    assert await case.runner.run_once()
    other = await case.imports.get(preview["job_id"])
    unproven = await case.build_plan("adopt", [name], key="different-import", import_record=other)
    assert unproven["conflicts"] == [{"relative_path": name, "code": "PATH_CONFLICT"}]
    second = await case.build_plan("adopt", [name], key="again")
    assert second["summary"]["counts_by_kind"] == {"adopt_strm": 1}
    assert (await case.execute(second))["state"] == "succeeded"
    next_url = urlsplit(path.read_text().strip())
    current = parse_qs(next_url.query)
    assert next_url.path == first_url.path and current["grant"] != initial["grant"]
    await case.grants.validate(artifact_id, current["grant"][0], current["token"][0])
    with pytest.raises(MediaWorkflowError, match="playback grant is invalid"):
        await case.grants.validate(artifact_id, initial["grant"][0], initial["token"][0])
    stale = await case.build_plan("rollback", [name], first["plan_id"], key="stale-first")
    assert stale["conflicts"] == [{"relative_path": name, "code": "PLAN_STALE"}]
    undo_again = await case.build_plan("rollback", [name], second["plan_id"], key="undo-again")
    assert (await case.execute(undo_again))["state"] == "succeeded"
    assert path.read_bytes() == case.contents[name]
    assert not await case.db.fetchall("SELECT 1 FROM mw_playback_grants WHERE revoked_at_ms IS NULL")


@pytest.mark.asyncio
@pytest.mark.parametrize("direction", ["adopt", "rollback"])
async def test_historical_plan_resumes_its_own_committed_write_without_duplicate_grants(legacy_cutover, monkeypatch, direction):
    from services.media_workflows.jobs.registry import JobExecution

    case = legacy_cutover
    name = "Film.strm"
    plan = await case.build_plan("adopt", [name])
    if direction == "rollback":
        assert (await case.execute(plan))["state"] == "succeeded"
        plan = await case.build_plan("rollback", [name], plan["plan_id"])
    _, admitted = await case.plan_commands.execute(_CONTEXT, "interrupted", plan["plan_id"], expected_revision=plan["revision"], digest=plan["digest"])
    now = case.jobs.clock()
    claim = await case.jobs.claim("old-runtime", now, 5000)
    assert claim.job_id == admitted["job_id"]
    job = await case.jobs.get(claim.job_id)

    async def interrupt_after_write(*args, **kwargs):
        raise RuntimeError("process stopped before action checkpoint")

    with monkeypatch.context() as crash:
        crash.setattr(case.adoption, "_project", interrupt_after_write)
        with pytest.raises(RuntimeError, match="before action checkpoint"):
            await case.adoption.execute_plan(JobExecution(claim, job, case.jobs, _CONTEXT, "test"), plan)
    written = (case.root / name).read_bytes()
    assert (await case.db.fetchone("SELECT state FROM mw_operation_receipts WHERE job_id=?", (claim.job_id,)))[0] == "confirmed"
    # Pre-upgrade plans did not record the source inode in their action. Their writer receipts already did.
    await case.db.execute("UPDATE mw_plan_actions SET before_json=json_remove(before_json,'$.before.file_identity') WHERE plan_id=?", (plan["plan_id"],))
    monkeypatch.setattr(case.jobs, "clock", lambda: now + 5001)
    assert await case.jobs.recover_expired(case.jobs.clock()) == 1
    assert await case.runner.run_once(case.jobs.clock())
    result = await case.jobs.get(claim.job_id)
    assert result["state"] == "succeeded" and result["result"]["completed"] == 1
    assert (case.root / name).read_bytes() == written
    assert (await case.db.fetchone("SELECT count(*) FROM mw_operation_receipts WHERE job_id=?", (claim.job_id,)))[0] == 1
    assert (await case.db.fetchone("SELECT count(*) FROM mw_playback_grants"))[0] == 1
    assert (await case.db.fetchone("SELECT count(*) FROM mw_playback_grants WHERE revoked_at_ms IS NULL"))[0] == (direction == "adopt")


def test_cutover_routes_publish_explicit_preview_commit_and_adoption():
    from fastapi import FastAPI

    from admin.routes_media_imports import router

    app = FastAPI()
    app.include_router(router)
    assert set(app.openapi()["paths"]) == {
        "/api/media/imports/mediahelp/preview",
        "/api/media/imports/{import_id}",
        "/api/media/imports/{import_id}/commit",
        "/api/media/imports/{import_id}/strm-plans",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("schedule_case", ["needs_review", "old_persisted", "equivalent"])
async def test_imported_strm_schedule_waits_for_an_explicit_choice(tmp_path, schedule_case):
    import httpx

    from integrations.media_workflows.credentials import credential_ref
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "legacy-schedules.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive(), allowed_roots=[tmp_path])
    runtime = app.state.media_workflows
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://cutover.test") as client,
    ):
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        original_cron = "30 1 * * *"
        payload = {
            "source_instance_id": "legacy-source",
            "binding_mapping": {"old-account": binding.binding_id},
            "native_base_url": "https://player.example.test",
            "strm_profiles": [
                {
                    "id": "legacy-profile",
                    "cloud_account_id": "old-account",
                    "root_id": "0",
                    "output_root": str(tmp_path),
                    "enabled": True,
                    "cron": original_cron,
                },
            ],
        }
        if schedule_case == "equivalent":
            payload["source_timezone"] = "UTC"

        async def request(method, route, *, body=None, key=None, status=200):
            headers = {"Idempotency-Key": key} if key else None
            response = await client.request(method, "/api/media/" + route, json=body, headers=headers)
            assert response.status_code == status, (response.status_code, response.text)
            return response.json()["data"] if status < 400 else response.json()["error"]

        preview = await request("POST", "imports/mediahelp/preview", body=payload, key="preview", status=202)
        assert await runtime.run_once(runtime.jobs.clock())
        import_url = f"imports/{preview['job_id']}"
        imported = await request("GET", import_url)
        (definition,) = imported["definitions"]
        report = definition["schedule_report"]
        assert report["original_cron"] == original_cron
        assert report["equivalent"] == (schedule_case == "equivalent")
        if schedule_case != "equivalent":
            assert report["reason"] == "LEGACY_TIMEZONE_REQUIRED"
        accepted = await request(
            "POST",
            import_url + "/commit",
            body={"expected_revision": imported["revision"], "digest": imported["digest"]},
            key="commit",
            status=202,
        )
        assert await runtime.run_once(runtime.jobs.clock())
        assert (await request("GET", f"jobs/{accepted['job_id']}"))["state"] == "succeeded"
        (mapping,) = (await request("GET", import_url))["mappings"]
        profile_id = mapping["local_id"]
        profile_url = f"strm-profiles/{profile_id}"
        if schedule_case == "old_persisted":
            await runtime.db.execute(
                "UPDATE mw_strm_profiles SET options_json=json_remove(options_json,'$.legacy_schedule_review') WHERE profile_id=?",
                (profile_id,),
            )
        initial = await request("GET", profile_url)
        assert not initial["enabled"] and initial["next_run_at"] is None
        renamed = await request(
            "PATCH",
            profile_url,
            body={"expected_revision": initial["revision"], "name": "Renamed"},
            key="rename",
        )
        toggle = {"expected_revision": renamed["revision"], "enabled": True, "schedule": {"enabled": True}}
        if schedule_case == "equivalent":
            result = await request("PATCH", profile_url, body=toggle, key="enable")
        else:
            rejected = await request("PATCH", profile_url, body=toggle, key="toggle-only", status=409)
            assert rejected["code"] == "LEGACY_SCHEDULE_REVIEW_REQUIRED"
            stored = await request("GET", profile_url)
            assert stored["revision"] == renamed["revision"] and stored["next_run_at"] is None
            result = await request(
                "PATCH",
                profile_url,
                key="explicit-schedule",
                body={**toggle, "schedule": {"enabled": True, "cron": original_cron, "timezone": "UTC"}},
            )
        assert result["enabled"] and result["next_run_at"]
        assert result["schedule"] == {"enabled": True, "cron": original_cron, "timezone": "UTC"}


@pytest.mark.asyncio
@pytest.mark.parametrize("schedule_case", ["missing_timezone", "old_pending_toggle", "old_running", "equivalent"])
async def test_imported_subscription_requires_review_before_scheduling(tmp_path, schedule_case):
    import httpx

    from integrations.media_workflows.credentials import credential_ref
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "legacy-subscriptions.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://cutover.test") as client,
    ):
        runtime = app.state.media_workflows

        async def request(method, route, *, body=None, key=None, status=200):
            response = await client.request(method, "/api/media/" + route, json=body, headers={"Idempotency-Key": key} if key else {})
            assert response.status_code == status, (response.status_code, response.text)
            return response.json()["data" if status < 400 else "error"]

        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        config = await request("GET", "config")
        await request(
            "PATCH",
            "config",
            key="configure",
            body={
                "expected_revision": config["revision"],
                "patch": {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://search.example.test"}}},
            },
        )
        original_cron = "30 1 * * *"
        definition = {
            "id": "old-film",
            "tmdb_id": 10,
            "media_type": "movie",
            "title": "Film",
            "cloud_account_id": "old",
            "root_id": "0",
            "cron": original_cron,
            "enabled": True,
        }
        if schedule_case == "equivalent":
            definition["timezone"] = "UTC"
        preview = await request(
            "POST",
            "imports/mediahelp/preview",
            body={"source_instance_id": "old-server", "binding_mapping": {"old": binding.binding_id}, "subscriptions": [definition]},
            key="preview",
            status=202,
        )
        assert await runtime.run_once(runtime.jobs.clock())
        import_url = f"imports/{preview['job_id']}"
        imported = await request("GET", import_url)
        report = imported["definitions"][0]["schedule_report"]
        assert report["original_cron"] == original_cron and report["equivalent"] == (schedule_case == "equivalent")
        commit = await request(
            "POST", import_url + "/commit", body={"expected_revision": imported["revision"], "digest": imported["digest"]}, key="commit", status=202
        )
        assert await runtime.run_once(runtime.jobs.clock())
        assert (await request("GET", f"jobs/{commit['job_id']}"))["state"] == "succeeded"
        (mapping,) = (await request("GET", import_url))["mappings"]
        sub_id = mapping["local_id"]
        url = f"subscriptions/{sub_id}"
        current = await request("GET", url)
        assert current["lifecycle"] == "paused" and current["next_run_at"] is None
        revision = {"expected_revision": current["revision"]}
        legacy_toggle = """UPDATE mw_subscriptions SET policy_json=json_set(
                           json_remove(policy_json,'$.legacy_schedule_review'),'$.schedule_enabled',json('true'))
                           WHERE subscription_id=?"""
        if schedule_case == "old_pending_toggle":
            # An earlier release could save the placeholder as enabled while the subscription was paused.
            await runtime.db.execute(legacy_toggle, (sub_id,))
            batch = await request("POST", "subscriptions/batch-resume", body={"items": [{"subscription_id": sub_id, **revision}]}, key="batch")
            assert batch["items"] == [{"subscription_id": sub_id, "status": "failed", "reason": "LEGACY_SCHEDULE_REVIEW_REQUIRED"}]
            rejected = await request("POST", url + "/resume", body=revision, key="resume-pending", status=409)
            assert rejected["code"] == "LEGACY_SCHEDULE_REVIEW_REQUIRED"
            disabled = await request("PATCH", url, body={**revision, "schedule": {"enabled": False}}, key="disable")
            revision = {"expected_revision": disabled["revision"]}
        current = await request("POST", url + "/resume", body=revision, key="resume")
        assert current["lifecycle"] == "active"
        if schedule_case == "equivalent":
            assert current["next_run_at"] and current["schedule"] == {"enabled": True, "cron": original_cron, "timezone": "UTC"}
            return
        assert current["next_run_at"] is None
        if schedule_case == "old_running":
            await runtime.db.execute(legacy_toggle, (sub_id,))
            async with runtime.db.transaction() as tx:
                await ScheduleStore(runtime.db).upsert_in(tx, "subscription", sub_id, current["schedule"]["cron"], current["schedule"]["timezone"], True)
            due = await runtime.db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE subject_id=?", (sub_id,))
            assert await runtime.scheduler.tick(due[0]) == 0
            assert (await runtime.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='subscription.run' AND subject_ref=?", (sub_id,)))[0] == 0
            current = await request("GET", url)
            assert current["next_run_at"] is None and not current["schedule"]["enabled"]
        revision = {"expected_revision": current["revision"]}
        rejected = await request("PATCH", url, body={**revision, "schedule": {"enabled": True}}, key="toggle-only", status=409)
        assert rejected["code"] == "LEGACY_SCHEDULE_REVIEW_REQUIRED"
        chosen = {"enabled": True, "cron": "15 2 * * *", "timezone": "Europe/Berlin"}
        result = await request("PATCH", url, body={**revision, "schedule": chosen}, key="confirm")
        assert result["schedule"] == chosen and result["next_run_at"]
        paused = await request("POST", url + "/pause", body={"expected_revision": result["revision"]}, key="pause")
        resumed = await request("POST", url + "/resume", body={"expected_revision": paused["revision"]}, key="resume-reviewed")
        assert resumed["schedule"] == chosen and resumed["next_run_at"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stored_before_fix", [False, True])
async def test_imported_blank_custom_name_can_be_resumed(tmp_path, stored_before_fix):
    import httpx

    from integrations.media_workflows.credentials import credential_ref
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "blank-subscription-name.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://cutover.test") as client,
    ):
        runtime = app.state.media_workflows

        async def request(method, route, *, body=None, key=None, status=200):
            response = await client.request(method, "/api/media/" + route, json=body, headers={"Idempotency-Key": key} if key else {})
            assert response.status_code == status, (response.status_code, response.text)
            return response.json()["data"] if status < 400 else response.json()["error"]

        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        config = await request("GET", "config")
        await request(
            "PATCH",
            "config",
            key="configure",
            body={
                "expected_revision": config["revision"],
                "patch": {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://search.example.test"}}},
            },
        )
        custom_name = " \t" if stored_before_fix else ""
        preview = await request(
            "POST",
            "imports/mediahelp/preview",
            key="preview",
            status=202,
            body={
                "source_instance_id": "old-server",
                "binding_mapping": {"old": binding.binding_id},
                "subscriptions": [
                    {
                        "id": "old-film",
                        "tmdb_id": 10,
                        "media_type": "movie",
                        "title": "Film",
                        "custom_name": custom_name,
                        "cloud_account_id": "old",
                        "root_id": "0",
                    }
                ],
            },
        )
        assert await runtime.run_once(runtime.jobs.clock())
        import_url = f"imports/{preview['job_id']}"
        frozen = await request("GET", import_url)
        assert not frozen["conflicts"]
        commit = await request(
            "POST",
            import_url + "/commit",
            body={"expected_revision": frozen["revision"], "digest": frozen["digest"]},
            key="commit",
            status=202,
        )
        assert await runtime.run_once(runtime.jobs.clock())
        assert (await request("GET", f"jobs/{commit['job_id']}"))["state"] == "succeeded"
        (mapping,) = (await request("GET", import_url))["mappings"]
        sub_id = mapping["local_id"]
        url = f"subscriptions/{sub_id}"
        if stored_before_fix:
            await runtime.db.execute("UPDATE mw_subscriptions SET display_name=? WHERE subscription_id=?", (custom_name, sub_id))
        current = await request("GET", url)
        assert current["lifecycle"] == "paused"
        if not stored_before_fix:
            assert current["display_name"] is None
        expected = {"expected_revision": current["revision"]}
        resumed = await request("POST", url + "/resume", body=expected, key="resume")
        assert resumed["lifecycle"] == "active" and resumed["display_name"] is None
        assert resumed["title"] == "Film"
        assert await request("POST", url + "/resume", body=expected, key="resume") == resumed
        errors = await request(
            "PATCH",
            url,
            body={"expected_revision": resumed["revision"], "display_name": ""},
            key="user-edit",
            status=422,
        )
        assert errors["details"]["fields"] == [{"loc": ["display_name"], "type": "string_too_short"}]


@pytest.mark.asyncio
async def test_mixed_legacy_path_mappings_keep_valid_entries_across_reopen(tmp_path):
    from contextlib import asynccontextmanager

    import httpx

    from integrations.media_workflows.credentials import credential_ref
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "mixed-import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)

    @asynccontextmanager
    async def session():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive(), allowed_roots=[tmp_path])
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://import.test") as client,
        ):
            yield client, app.state.media_workflows

    async def read(client, route):
        response = await client.get("/api/media/" + route)
        assert response.status_code == 200, response.text
        return response.json()["data"]

    async with session() as (client, runtime):
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        task = {"cloud_account_id": "old", "output_root": str(tmp_path), "root_id": "0"}
        response = await client.post(
            "/api/media/imports/mediahelp/preview",
            headers={"Idempotency-Key": "mixed-preview"},
            json={
                "source_instance_id": "mixed-exports",
                "binding_mapping": {"old": binding.binding_id},
                "native_base_url": "https://player.example.test",
                "strm_profiles": [
                    {**task, "id": "mixed", "path_mappings": [None, {"id": "valid", "minFileSize": 123}, 42]},
                    {**task, "id": "wrong-container", "path_mappings": {"id": "not-list"}},
                    {**task, "id": "no-mappings"},
                ],
            },
        )
        assert response.status_code == 202, response.text
        preview_job = response.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        job = await read(client, "jobs/" + preview_job)
        assert job["state"] == "succeeded", job["error"]
        import_url = "imports/" + preview_job
        preview = await read(client, import_url)
        assert {entry["external_id"] for entry in preview["definitions"]} == {"mixed:valid", "no-mappings:no-mappings"}
        assert {(item["external_id"], item["code"]) for item in preview["conflicts"]} == {
            ("mixed:0", "VALIDATION_ERROR"),
            ("mixed:2", "VALIDATION_ERROR"),
            ("wrong-container:0", "VALIDATION_ERROR"),
        }

    async with session() as (client, runtime):
        reread = await read(client, import_url)
        assert reread["conflicts"] == preview["conflicts"] and reread["digest"] == preview["digest"]
        response = await client.post(
            "/api/media/" + import_url + "/commit",
            json={"expected_revision": reread["revision"], "digest": reread["digest"]},
            headers={"Idempotency-Key": "mixed-commit"},
        )
        assert response.status_code == 202, response.text
        commit_job = response.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        assert (await read(client, "jobs/" + commit_job))["state"] == "succeeded"

    async with session() as (client, _):
        imported = await read(client, import_url)
        assert imported["conflicts"] == preview["conflicts"]
        assert {row["external_id"] for row in imported["mappings"]} == {"mixed:valid", "no-mappings:no-mappings"}
        profiles = (await read(client, "strm-profiles"))["items"]
        assert sorted(profile["min_file_size_bytes"] for profile in profiles) == [0, 123]
        assert all(not profile["enabled"] for profile in profiles)


class _BudgetWorld:
    """Share expansions and pauses the search fakes recorded, and whether expansion still finds the film."""

    def __init__(self):
        self.calls, self.delays = [], []
        self.return_matches = True


class _FixtureFilmCatalog:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert media_type == "movie"
        return {"id": tmdb_id, "title": "Fixture Film", "release_date": "2024-01-01"}


def _budget_expander(world):
    from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
    from domain.media_workflows.library import EpisodeKey, MediaEvidence

    async def expand(hit, deadline, candidates_limit, *, query):
        world.calls.append(query.tmdb_id)
        if not world.return_matches:
            return ExpandedShare((), True, None, None)
        candidate = SourceCandidate(
            hit.hit_id,
            "pan115",
            {"file_id": hit.hit_id, "name": "Fixture Film.mkv"},
            hit.secret_ref,
            MediaEvidence("Fixture Film", 2024, (EpisodeKey("movie", query.tmdb_id, -1, -1),), {}, 1, ()),
            500,
            None,
            hit.provenance,
        )
        return ExpandedShare((candidate,), True, None, None)

    return expand


def _delay_recorder(world):
    async def record_delay(seconds):
        world.delays.append(seconds)

    return record_delay


async def _pansou_six_shares(url, params, timeout):
    import httpx

    assert url == "https://search.example.test/api/search"
    rows = [{"url": f"https://115.com/s/fixture{idx}", "note": "Fixture Film"} for idx in range(6)]
    return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"115": rows}}})


def _prohibit_network(*args, **kwargs):
    pytest.fail("Unmocked network operation during local import acceptance")


@contextlib.asynccontextmanager
async def _budget_session(path, expand):
    import httpx

    from ports.app_context import bind_ctx, reset_ctx
    from tests.media_workflows_support import build_test_app

    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    token = bind_ctx(SimpleNamespace(tmdb_gateway=_FixtureFilmCatalog()))
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://import.test") as client,
        ):
            runtime = app.state.media_workflows
            runtime.search.expand_share = expand
            yield client, runtime
    finally:
        reset_ctx(token)


async def _api(client, method, route, *, body=None, key=None, status=200):
    response = await client.request(
        method,
        "/api/media/" + route,
        json=body,
        headers={"Idempotency-Key": key} if key else None,
    )
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()["data"]


async def _import_budgeted_subscription(client, runtime, legacy_budget, global_budget):
    """Import a legacy subscription with its own validation budget, add two native ones, and strip the stored budget from one of them."""
    from integrations.media_workflows.credentials import credential_ref

    binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
    config = await _api(client, "GET", "config")
    await _api(
        client,
        "PATCH",
        "config",
        key="config",
        body={
            "expected_revision": config["revision"],
            "patch": {
                "search": {
                    "sources": [{"id": "pansou", "enabled": True}],
                    "pansou": {"base_url": "https://search.example.test"},
                    "validation": global_budget,
                },
            },
        },
    )
    receipt = await _api(
        client,
        "POST",
        "imports/mediahelp/preview",
        key="budget-preview",
        status=202,
        body={
            "source_instance_id": "old-model",
            "binding_mapping": {"old": binding.binding_id},
            "subscriptions": [
                {
                    "id": "legacy-film",
                    "media_type": "movie",
                    "tmdb_id": 10,
                    "title": "Fixture Film",
                    "cloud_account_id": "old",
                    "root_id": "0",
                    "max_validate_links": 3,
                    "max_valid_links": 2,
                    "validate_interval": 8,
                }
            ],
        },
    )
    assert await runtime.run_once(runtime.jobs.clock())
    import_path = f"imports/{receipt['job_id']}"
    preview = await _api(client, "GET", import_path)
    assert preview["definitions"][0]["validation_budget"] == legacy_budget
    commit = await _api(
        client,
        "POST",
        import_path + "/commit",
        key="budget-commit",
        status=202,
        body={"expected_revision": preview["revision"], "digest": preview["digest"]},
    )
    assert await runtime.run_once(runtime.jobs.clock())
    assert (await _api(client, "GET", f"jobs/{commit['job_id']}"))["state"] == "succeeded"
    legacy_id = (await _api(client, "GET", import_path))["mappings"][0]["local_id"]
    native = {}
    for tmdb_id in (11, 12):
        created = await _api(
            client,
            "POST",
            "subscriptions",
            key=f"new-{tmdb_id}",
            status=201,
            body={"media_type": "movie", "tmdb_id": tmdb_id, "title": "Fixture Film", "target": {"binding_id": binding.binding_id, "root_id": "0"}},
        )
        native[tmdb_id] = created["subscription"]
    await runtime.db.execute(
        "UPDATE mw_subscriptions SET policy_json=json_remove(policy_json,'$.validation_budget') WHERE subscription_id=?",
        (native[12]["subscription_id"],),
    )
    return legacy_id, native


async def _assert_each_search_uses_its_own_budget(client, runtime, world, legacy, native):
    """The imported subscription validates 2 of 6 shares with an 8 s pause; native ones use the global budget of 4."""
    for tmdb_id, definition in ((10, legacy), *native.items()):
        world.calls.clear()
        world.delays.clear()
        result = await _api(
            client,
            "POST",
            f"subscriptions/{definition['subscription_id']}/search",
            key=f"verify-{tmdb_id}",
            status=202,
            body={"expected_revision": definition["revision"]},
        )
        assert await runtime.run_once(runtime.jobs.clock())
        summary = await _api(client, "GET", f"search-results/{result['job_id']}")
        expect = 2 if tmdb_id == 10 else 4
        assert world.calls == [tmdb_id] * expect
        assert world.delays == ([8] if tmdb_id == 10 else [])
        assert summary["truncated"] and summary["counts"]["validation_unchecked"] == 6 - expect
        assert summary["counts"]["accepted"] == expect


async def _assert_run_stops_at_the_imported_budget(client, runtime, world, legacy, legacy_path, global_budget):
    """Without matches the imported run tries 3 shares with two 8 s pauses, fails incomplete, and leaves the global budget alone."""
    world.calls.clear()
    world.delays.clear()
    world.return_matches = False
    active = await _api(
        client,
        "POST",
        legacy_path + "/resume",
        key="resume",
        body={"expected_revision": legacy["revision"]},
    )
    receipt = await _api(
        client,
        "POST",
        legacy_path + "/run",
        key="run-limited",
        status=202,
        body={"expected_revision": active["revision"]},
    )
    await advance_job(runtime.runner, runtime.jobs, receipt["job_id"])
    assert world.calls == [10, 10, 10] and world.delays == [8, 8]
    job = await _api(client, "GET", f"jobs/{receipt['job_id']}")
    assert job["state"] == "failed" and job["result"]["outcome"] == "search_incomplete"
    assert job["result"]["search"]["truncated"]
    assert job["result"]["search"]["counts"]["validation_unchecked"] == 3
    assert (await _api(client, "GET", "config"))["values"]["search"]["validation"] == global_budget


@pytest.mark.asyncio
async def test_imported_validation_budget_applies_only_to_its_own_preview_and_run(tmp_path, monkeypatch):
    import asyncio

    import httpx

    from application.usecases.media_workflows import search as search_module
    from integrations.media_workflows.pansou import PansouSource

    world = _BudgetWorld()
    expand = _budget_expander(world)
    monkeypatch.setattr(PansouSource, "_get", staticmethod(_pansou_six_shares))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _prohibit_network)
    monkeypatch.setattr(search_module, "asyncio", SimpleNamespace(timeout=asyncio.timeout, sleep=_delay_recorder(world)))
    path = tmp_path / "imported-budget.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)

    legacy_budget = {"max_attempted": 3, "max_valid_discovered": 2, "interval_seconds": 8}
    global_budget = {"max_attempted": 4, "max_valid_discovered": 4, "interval_seconds": 0}
    async with _budget_session(path, expand) as (client, runtime):
        legacy_id, native = await _import_budgeted_subscription(client, runtime, legacy_budget, global_budget)

    async with _budget_session(path, expand) as (client, runtime):
        legacy_path = f"subscriptions/{legacy_id}"
        legacy = await _api(client, "GET", legacy_path)
        assert legacy["policy"]["validation_budget"] == legacy_budget
        await _assert_each_search_uses_its_own_budget(client, runtime, world, legacy, native)
        await _assert_run_stops_at_the_imported_budget(client, runtime, world, legacy, legacy_path, global_budget)
