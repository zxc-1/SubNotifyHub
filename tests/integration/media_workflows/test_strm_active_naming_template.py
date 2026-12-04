import pytest

from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.schedules import ScheduleStore
from services.media_workflows.strm.cleanup import StrmCleanup
from services.media_workflows.strm.templates import DEFAULT_FILENAME_TEMPLATE
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture
from tests.unit.media_workflows.test_strm_generator import scan
from tests.unit.media_workflows.test_strm_organized import analyze, organized

strm_db = _strm_fixture
pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(("custom_profile", "edit_type", "stale"), [(False, "movie", True), (False, "tv", False), (True, "movie", False)])
async def test_organized_strm_uses_frozen_effective_movie_template(strm_db, tmp_path, custom_profile, edit_type, stale):
    jobs, store, drive, scanner, analyses, generator, profile = await organized(strm_db, tmp_path)
    db, _, path = strm_db
    plans, requests = PlanStore(db), IdempotencyStore(db, MediaSecretVault.open(path))
    commands = StrmCommands(db, store, jobs, requests, plans, ScheduleStore(db), drive, (tmp_path,))
    handlers = StrmHandlers(generator, StrmCleanup(db, generator.writer, generator.grants, drive), plans, OutboxStore(db))
    dispatcher = PlanDispatcher(plans, strm=handlers.execute_plan)
    registry = JobRegistry()
    handlers.register(registry)
    registry.register("plan.execute", dispatcher.execute)
    runner = JobRunner(jobs, registry, worker_id="strm-template", lease_ms=60_000, heartbeat_ms=500)
    snapshot = await scan(jobs, scanner)
    ref, _ = await analyze(jobs, analyses, snapshot, "Catalog")
    ctx = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
    if not custom_profile:
        _, profile = await commands.update(ctx, "use-default", profile["profile_id"], profile["revision"], {"filename_template": DEFAULT_FILENAME_TEMPLATE})
    templates = [
        {"template_id": kind, "name": kind, "media_type": kind, "active": True, "file_template": "Active.{tmdb_id}.{title}{extension}"}
        for kind in ("movie", "tv")
    ]
    config = ConfigStore(db)
    async with db.transaction() as tx:
        await config.update_in(tx, 1, {"organization": {"templates": templates}}, "tester")
    _, preview = await commands.trigger(ctx, "preview", profile["profile_id"], {"snapshot_id": snapshot, "analysis_ref": ref}, preview=True)
    async with db.transaction() as tx:
        changed = [{**template, "file_template": "New.{title}{extension}"} if template["media_type"] == edit_type else template for template in templates]
        await config.update_in(tx, 2, {"organization": {"templates": changed}}, "tester")
    assert await runner.run_once()
    result = await jobs.get(preview["job_id"])
    assert result["state"] == "succeeded", result
    plan_id = result["result"]["plan_id"]
    plan = await plans.get(plan_id)
    (action,) = (await plans.actions(plan_id))["items"]
    expected = "Catalog (2024).strm" if custom_profile else "Active.32.Catalog.strm"
    assert action["after"]["relative_path"] == expected
    confirmer = PlanCommands(plans, jobs, requests, dispatcher)
    if stale:
        with pytest.raises(MediaWorkflowError) as error:
            await confirmer.execute(ctx, "confirm", plan_id, expected_revision=plan["revision"], digest=plan["digest"])
        assert error.value.code == "PLAN_STALE"
    else:
        _, execute = await confirmer.execute(ctx, "confirm", plan_id, expected_revision=plan["revision"], digest=plan["digest"])
        assert await runner.run_once()
        assert (await jobs.get(execute["job_id"]))["state"] == "succeeded"
        assert (tmp_path / "organized" / expected).is_file()
