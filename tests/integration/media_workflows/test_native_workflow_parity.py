"""MediaHelp workflow compatibility through real commands and fake external boundaries."""

import json

import httpx
import pytest
from fastapi import FastAPI

from tests.integration.media_workflows.test_native_entrypoints import native_env as _native_fixture
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture

native_env = _native_fixture
strm_db = _strm_fixture


async def create_from_forward():
    from forward_bridge.routes_subscription import subscription_router

    app = FastAPI()
    app.include_router(subscription_router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://audit.test") as client:
        response = await client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "fixture-forward"},
            json={"tmdbid": "32", "type": "tv", "name": "Fixture TV", "season": 1},
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["uuid"]


@pytest.mark.asyncio
async def test_legacy_creation_keeps_periodic_subscription(native_env, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("unexpected external request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    db, backend, _ = native_env
    subscription_id = await create_from_forward()
    schedule = await db.fetchone("SELECT enabled FROM mw_schedules WHERE subject_id=?", (subscription_id,))
    initial = await db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='subscription.run'")
    print(json.dumps({"case": "forward_periodic", "schedule_enabled": schedule[0], "initial_jobs": initial[0]}))
    assert initial[0] == 1
    assert schedule[0] == 1, "Forward accepted a subscription but left its recurring schedule disabled"


@pytest.mark.asyncio
async def test_legacy_creation_uses_existing_strm_mapping(native_env, tmp_path, monkeypatch):
    from services.media_workflows.stores.strm import StrmProfile, StrmStore

    def no_network(*args, **kwargs):
        pytest.fail("unexpected external request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    db, backend, _ = native_env
    profile = await StrmStore(db).create(
        StrmProfile(name="Existing mapping", binding_id="b", cloud_root_id="0", output_root=str(tmp_path / "strm"), base_url="http://play.test")
    )
    subscription_id = await create_from_forward()
    row = await db.fetchone("SELECT policy_json,strm_profile_id FROM mw_subscriptions WHERE subscription_id=?", (subscription_id,))
    policy = json.loads(row[0])
    print(
        json.dumps({"case": "forward_strm", "matching_profile_enabled": profile["enabled"], "generate_strm": policy["generate_strm"], "linked_profile": row[1]})
    )
    assert policy["generate_strm"] is True and row[1] == profile["profile_id"], "Existing STRM mapping was not connected to the accepted subscription"


@pytest.mark.asyncio
@pytest.mark.parametrize("mapping_count,code", [(0, "STRM_MAPPING_NOT_FOUND"), (2, "STRM_MAPPING_AMBIGUOUS")])
async def test_compatibility_reports_unresolved_mapping(native_env, tmp_path, mapping_count, code):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from services.media_workflows.stores.strm import StrmProfile, StrmStore

    db, backend, _ = native_env
    for number in range(mapping_count):
        await StrmStore(db).create(
            StrmProfile(name=str(number), binding_id="b", cloud_root_id="0", output_root=str(tmp_path / str(number)), base_url="http://play.test")
        )
    result = await backend.ensure(library_actor("forward", "bridge"), subscription_payload(32, "Fixture TV", "tv", 1), "mapping")
    assert code in {warning["code"] for warning in result["warnings"]}
    assert result["subscription"]["policy"]["generate_strm"] is False


@pytest.mark.asyncio
async def test_compatibility_preserves_explicit_opt_out_and_replay(native_env, tmp_path):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from services.media_workflows.stores.strm import StrmProfile, StrmStore

    db, backend, _ = native_env
    profile = await StrmStore(db).create(
        StrmProfile(name="Existing", binding_id="b", cloud_root_id="0", output_root=str(tmp_path / "strm"), base_url="http://play.test")
    )
    payload = {**subscription_payload(32, "Fixture TV", "tv", 1), "schedule": {"enabled": False}, "policy": {"generate_strm": False}}
    actor = library_actor("forward", "bridge")
    result = await backend.ensure(actor, payload, "opt-out")
    await db.execute("UPDATE mw_strm_profiles SET enabled=0 WHERE profile_id=?", (profile["profile_id"],))
    assert await backend.ensure(actor, payload, "opt-out") == result
    assert result["subscription"]["schedule"]["enabled"] is False
    assert result["subscription"]["policy"]["generate_strm"] is False


@pytest.mark.asyncio
async def test_compatibility_does_not_reactivate_existing_paused_subscription(native_env):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload

    _, backend, _ = native_env
    actor = library_actor("forward", "bridge")
    payload = {**subscription_payload(32, "Fixture TV", "tv", 1), "run_immediately": False}
    first = await backend.ensure(actor, payload, "first")
    item = first["subscription"]
    paused = await backend.pause(actor, item["subscription_id"], item["revision"], "pause")
    replay = await backend.ensure(actor, payload, "new-request")
    assert not replay["created"]
    assert replay["subscription"]["lifecycle"] == "paused"
    assert replay["subscription"]["schedule"]["enabled"] == paused["schedule"]["enabled"]


@pytest.mark.asyncio
async def test_compatibility_defaults_show_periodic_schedule(native_env):
    from application.usecases.subscription_entrypoints import library_actor

    _, backend, _ = native_env
    assert (await backend.defaults(library_actor("forward", "bridge")))["schedule"]["enabled"] is True


@pytest.mark.asyncio
async def test_compatibility_chooses_nearest_ancestor_mapping(native_env, tmp_path):
    from application.usecases.subscription_entrypoints import library_actor, subscription_payload
    from domain.media_workflows.library import CloudEntry
    from services.media_workflows.stores.strm import StrmProfile, StrmStore

    db, backend, _ = native_env
    drive = backend._runtime.subscription_commands.drive
    drive.add(CloudEntry("b", "series", "0", "Series", True, 0, None, None, None))
    drive.add(CloudEntry("b", "show", "series", "Show", True, 0, None, None, None))
    profiles = []
    for root in ("0", "series"):
        profiles.append(
            await StrmStore(db).create(
                StrmProfile(name=root, binding_id="b", cloud_root_id=root, output_root=str(tmp_path / root), base_url="http://play.test")
            )
        )
    payload = {**subscription_payload(32, "Fixture TV", "tv", 1), "target": {"binding_id": "b", "root_id": "show"}}
    result = await backend.ensure(library_actor("forward", "bridge"), payload, "ancestor")
    assert result["subscription"]["strm_profile_id"] == profiles[1]["profile_id"]


@pytest.mark.asyncio
async def test_failed_subscription_still_queues_failure_notification(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import (
        _activate_manual_subscription,
        _finish_subscription,
        _wire_manual_subscription,
    )

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.mkv", (1,))}, (-1,))

    async def expired_share(*args, **kwargs):
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic audit source access rejected")

    monkeypatch.setattr(drive, "receive_share_file", expired_share)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"postprocess": {"notify": True, "emby_refresh": False}})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "audit-failure")
    job = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    notifications = await commands.db.fetchone("SELECT count(*) FROM mw_outbox WHERE job_id=? AND kind='notify'", (receipt.job_id,))
    print(json.dumps({"case": "failure_notification", "job_state": job["state"], "error": job["error"], "run_notifications": notifications[0]}))
    assert job["state"] == "failed"
    assert notifications[0] == 1, "Failed subscription with notify enabled produced no run notification"
    assert not await runner.run_once()
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_outbox WHERE job_id=?", (receipt.job_id,)))[0] == 1


@pytest.mark.asyncio
async def test_rejected_share_does_not_block_an_alternative_for_same_episode(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import (
        _activate_manual_subscription,
        _finish_subscription,
        _wire_manual_subscription,
    )

    sources = {key: ("Show.S01E01.1080p.mkv", (1,)) for key in ("a", "b")}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    original = drive.receive_share_file
    attempts = []

    async def first_source_rejected(binding_id, share_code, receive_code, source_file_id, parent_id):
        attempts.append(source_file_id)
        if source_file_id == "a":
            raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic first source rejection")
        return await original(binding_id, share_code, receive_code, source_file_id, parent_id)

    monkeypatch.setattr(drive, "receive_share_file", first_source_rejected)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "audit-alternative")
    job = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    print(json.dumps({"case": "alternative_candidate", "attempts": attempts, "job_state": job["state"], "counts": job["result"]["counts"]}))
    assert attempts == ["a", "b"] and job["state"] == "succeeded", "Known rejection of one source blocked the verified alternative"


@pytest.mark.asyncio
async def test_cloud_file_without_prior_native_index_is_not_downloaded_again(strm_db):
    from dataclasses import replace

    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import (
        _activate_manual_subscription,
        _finish_subscription,
        _wire_manual_subscription,
    )

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.WEB-DL.1080p.mkv", (1,))}, (-1,))
    existing = replace(drive.sources["e01"], file_id="already-present", parent_id="root", name="Show.S01E01.1080p.mkv")
    drive.add(existing)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "audit-existing")
    job = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    attempts = [call for call in drive.calls if call[0] == "receive"]
    duplicates = [entry.file_id for entry in drive.entries.values() if not entry.is_dir and entry.parent_id == "root" and entry.sha1 == existing.sha1]
    print(json.dumps({"case": "unindexed_inventory", "receive_calls": attempts, "same_content_target_files": duplicates, "job_state": job["state"]}))
    assert not attempts, "Unindexed but already present media was acquired again"


@pytest.mark.asyncio
@pytest.mark.parametrize("keep_following,offsets,expected", [(False, (-1, 1), "paused"), (True, (-1, 1), "active"), (False, (1,), "active")])
async def test_continue_ongoing_controls_following_without_claiming_future_complete(strm_db, keep_following, offsets, expected):
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.mkv", (1,))}, offsets)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"continue_ongoing": keep_following})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "follow")
    job = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    saved = await commands.get(actor, item["subscription_id"])
    assert saved["lifecycle"] == expected
    assert job["result"]["completion"] == "incomplete"


@pytest.mark.asyncio
async def test_failure_before_acquisition_has_one_notification(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    commands, _, runner, now = await _wire_manual_subscription(strm_db, {}, (-1,))
    pipeline = runner._registry.handler("subscription.run").__self__

    async def unavailable(*args):
        raise MediaWorkflowError("UPSTREAM_ERROR", "Synthetic catalog failure")

    monkeypatch.setattr(pipeline.metadata, "details", unavailable)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"postprocess": {"notify": True, "emby_refresh": True}})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "metadata-failure")
    job = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    assert job["state"] == "failed"
    rows = await commands.db.fetchall("SELECT kind,payload_json FROM mw_outbox WHERE job_id=?", (receipt.job_id,))
    assert len(rows) == 1 and rows[0]["kind"] == "notify"
    assert json.loads(rows[0]["payload_json"])["kind"] == "media.subscription.failed"


async def finish_or_review(runner, jobs, job_id, now):
    for _ in range(100):
        worked = await runner.run_once()
        job = await jobs.get(job_id)
        if job["state"] in {"succeeded", "failed", "partial_success", "waiting_review"}:
            return job
        if not worked:
            now[0] += 5000
    pytest.fail(f"Subscription did not settle: {job}")


@pytest.mark.asyncio
async def test_incomplete_inventory_scan_never_acquires(strm_db):
    from domain.media_workflows.errors import MediaWorkflowError
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.mkv", (1,))}, (-1,))
    drive.pages["binding", "root", None] = MediaWorkflowError("UPSTREAM_ERROR", "Synthetic unreadable inventory")
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "scan-failure")
    job = await finish_or_review(runner, commands.jobs, receipt.job_id, now)
    assert job["state"] in {"failed", "waiting_review"}
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='library.scan'"))[0] == 1
    assert not [call for call in drive.calls if call[0] in {"receive", "mkdir", "move"}]


@pytest.mark.asyncio
async def test_organize_opt_in_builds_confirmed_analysis_and_plan_automatically(strm_db):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from application.usecases.media_workflows.previews import PlanBuilders
    from application.usecases.media_workflows.subscription_organizer import SubscriptionOrganizer
    from services.media_workflows.library.organizer import Organizer
    from services.media_workflows.library.planner import OrganizationPlanner
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.receipts import ReceiptStore
    from tests.integration.media_workflows.test_subscription_api import operator
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.1080p.mkv", (1,))}, (-1,))
    jobs, db = commands.jobs, commands.db
    analyses, plans = AnalysisStore(db, jobs), PlanStore(db)
    planner = OrganizationPlanner(analyses, plans, drive, jobs)
    organizer = Organizer(analyses, plans, drive, jobs, ReceiptStore(db, jobs))
    dispatcher = PlanDispatcher(plans, organize=organizer.execute_plan, organize_control=organizer.reconcile_plan)
    registry = runner._registry
    registry.register("plan.build", PlanBuilders({"organize": planner.handle}).handle)
    registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
    pipeline = registry.handler("subscription.run").__self__
    pipeline.organize = SubscriptionOrganizer(analyses, plans, PlanCommands(plans, jobs, commands.requests, dispatcher), jobs)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"organize": True})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "organize")
    job = await finish_or_review(runner, jobs, receipt.job_id, now)
    assert job["state"] == "succeeded", job
    assert [call for call in drive.calls if call[0] == "move"]
    plan = await db.fetchone("SELECT plan_id FROM mw_plans WHERE kind='organize'")
    assert plan and (await plans.get(plan[0]))["state"] == "complete"
    assert (await db.fetchone("SELECT count(*) FROM mw_analyses WHERE confirmed_revision=revision"))[0] >= 1
