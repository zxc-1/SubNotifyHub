import json

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from services.media_workflows.stores.analysis import AnalysisStore
from tests.integration.media_workflows.test_deep_workflow_parity import correct, start, wire_organizer
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription
from tests.media_workflows_support import advance_job, build_test_app
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_final", [False, True])
async def test_resume_inventory_quality_review_rechecks_the_corrected_file(strm_db, legacy_final):
    commands, drive, runner, now, actor, item = await start(
        strm_db, sources={}, policy={"quality": {"min_resolution": "1080p"}, "organize": True, "postprocess": {"notify": True}}
    )
    await wire_organizer(commands, drive, runner)
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.mkv", False, 5, "a" * 40, None, 1))
    run = await commands.run(actor, item["subscription_id"], item["revision"], "review-quality")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["result"]["outcome"] == "inventory_review_required", review
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
    if legacy_final:
        await commands.db.execute(
            "UPDATE mw_job_steps SET state='confirmed',checkpoint_json=json_set(checkpoint_json,'$.state','confirmed') WHERE job_id=? AND step_key='finalize'",
            (run.job_id,),
        )
    original_final = await commands.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='finalize'", (run.job_id,))
    await commands.jobs.resume(run.job_id, review["revision"], "recheck the current inventory")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["attempt_no"] == 1
    # A different, verifiably eligible file is now in the subscription root.
    drive.add(CloudEntry("binding", "replacement", "root", "Show.S01E01.1080p.mkv", False, 6, "b" * 40, None, 2))
    await commands.jobs.resume(run.job_id, review["revision"], "added a verifiable replacement")
    pending_scan = await advance_job(runner, commands.jobs, run.job_id, now=now, child_kind="library.scan")
    assert pending_scan["state"] == "queued"
    reopened = build_test_app(strm_db[2], enabled=True, drive_factory=lambda _: drive)
    async with reopened.router.lifespan_context(reopened):
        runtime = reopened.state.media_workflows
        result = await advance_job(runtime.runner, runtime.jobs, run.job_id, now=now)
        assert (await runtime.jobs.get(pending_scan["job_id"]))["state"] == "succeeded"
    scan_count = await commands.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='library.scan' AND parent_job_id=?", (run.job_id,))
    assert scan_count[0] == 3
    assert result["state"] == "succeeded", result
    assert result["result"]["counts"]["verified"] == 1
    assert result["attempt_no"] == 1
    assert not [call for call in drive.calls if call[0] == "receive"]
    assert not await commands.db.fetchone("SELECT 1 FROM mw_plans WHERE kind='organize'")
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
    assert (await commands.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='finalize'", (run.job_id,)))[0] == original_final[
        0
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("organize", [False, True])
async def test_inventory_review_with_received_file_notifies_once_after_resume(strm_db, organize):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e02": ("Show.S01E02.1080p.mkv", (2,))}, (-1, -1))
    if organize:
        await wire_organizer(commands, drive, runner)
    actor = operator()
    item = await _activate_manual_subscription(
        commands, actor, {"mode": "explicit", "seasons": [1]}, {"organize": organize, "quality": {"min_resolution": "1080p"}, "postprocess": {"notify": True}}
    )
    drive.add(CloudEntry("binding", "unknown", "root", "Show.S01E01.mkv", False, 5, "a" * 40, None, 1))
    run = await commands.run(actor, item["subscription_id"], item["revision"], "review-after-receive")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review", review
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e02")]
    plans = await commands.db.fetchall("SELECT plan_id FROM mw_plans WHERE kind='organize'")
    assert len(plans) == int(organize)
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
    drive.add(CloudEntry("binding", "replacement", "root", "Show.S01E01.1080p.mkv", False, 6, "b" * 40, None, 2))
    await commands.jobs.resume(run.job_id, review["revision"], "added eligible episode one")
    result = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert result["state"] == "succeeded" and result["result"]["counts"]["missing"] == 0, result
    assert len(await commands.db.fetchall("SELECT 1 FROM mw_outbox WHERE job_id=? AND kind='notify'", (run.job_id,))) == 1
    for _ in range(3):
        await runner.run_once(now[0])
    assert len(await commands.db.fetchall("SELECT 1 FROM mw_outbox WHERE job_id=? AND kind='notify'", (run.job_id,))) == 1
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e02")]
    assert await commands.db.fetchall("SELECT plan_id FROM mw_plans WHERE kind='organize'") == plans
    assert (await drive.stat("binding", "replacement")).parent_id == "root"


@pytest.mark.asyncio
@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.parametrize("legacy", [False, True])
async def test_retry_selects_only_for_new_inventory_gaps(strm_db, monkeypatch, lost, legacy):
    sources = {"e01": ("Show.S01E01.1080p.mkv", (1,)), "e02": ("Show.S01E02.1080p.mkv", (2,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    original = drive.receive_share_file

    async def reject(*args):
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "fixture unavailable")

    monkeypatch.setattr(drive, "receive_share_file", reject)
    run = await commands.run(actor, item["subscription_id"], item["revision"], "new-gap")
    partial = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert partial["state"] == "partial_success" and partial["error"]["code"] == "SHARE_ACCESS_REJECTED", partial
    if legacy:
        await commands.db.execute(
            "UPDATE mw_job_steps SET checkpoint_json=json_remove(checkpoint_json,'$.missing') WHERE job_id=? AND step_key='select'", (run.job_id,)
        )
    if lost:
        del drive.entries["binding", "existing"]
    monkeypatch.setattr(drive, "receive_share_file", original)
    pipeline = runner._registry.handler("subscription.run").__self__

    async def already_discovered(*args, **kwargs):
        pytest.fail("complete source discovery was repeated on retry")

    monkeypatch.setattr(pipeline.search, "discover_for_job", already_discovered)
    if not lost:

        async def unavailable_share(*args, **kwargs):
            pytest.fail("a complete selection was expanded again for the same missing episodes")

        monkeypatch.setattr(pipeline.search, "expand_share", unavailable_share)
    await commands.jobs.retry(run.job_id, partial["revision"])
    result = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert result["state"] == "succeeded" and result["result"]["counts"]["missing"] == 0, result
    assert sorted(call[1] for call in drive.calls if call[0] == "receive") == (["e01", "e02"] if lost else ["e02"])


async def _held_by_a_renamed_season(commands, drive, runner, now, actor, item):
    """Verify S01E01 under "Season 1", then rename that folder: the next round's inventory analysis must hold the run for review.

    A same-title file without an episode number no longer holds a run, so a changed identity of an already verified file does.
    """
    from dataclasses import replace

    folder = CloudEntry("binding", "season", "series", "Season 1", True, 0, None, None, 1)
    drive.add(CloudEntry("binding", "series", "root", "Show {tmdb-99}", True, 0, None, None, 1))
    drive.add(folder)
    drive.add(CloudEntry("binding", "existing", "season", "E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "verify-season-one")
    verified = await advance_job(runner, commands.jobs, first.job_id, now=now)
    drive.add(replace(folder, name="Season 2"))
    current = await commands.get(actor, item["subscription_id"])
    run = await commands.run(actor, item["subscription_id"], current["revision"], "renamed-season")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["error"]["code"] == "ANALYSIS_REVIEW_REQUIRED", review
    return first, verified, run, review


@pytest.mark.asyncio
async def test_inventory_review_reference_does_not_pin_delivery_of_newly_acquired_files(strm_db):
    sources = {"e02": ("Show.S01E02.1080p.mkv", (2,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    await wire_organizer(commands, drive, runner)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"organize": True})
    pipeline = runner._registry.handler("subscription.run").__self__
    expand = pipeline.search.expand_share
    failures = [MediaWorkflowError("UPSTREAM_ERROR", "Synthetic share listing unavailable", retryable=True)]

    async def first_listing_fails(*args, **kwargs):
        if failures:
            raise failures.pop()
        return await expand(*args, **kwargs)

    # The first round cannot list the share, so episode two is still missing when the renamed folder holds the next one.
    pipeline.search.expand_share = first_listing_fails
    _, verified, run, review = await _held_by_a_renamed_season(commands, drive, runner, now, actor, item)
    assert verified["state"] == "succeeded" and not [call for call in drive.calls if call[0] == "receive"], verified
    analysis_id = review["result"]["analysis_id"]
    analyses = AnalysisStore(commands.db, commands.jobs)
    await correct(analyses, analysis_id, 1)
    ref = {"analysis_id": analysis_id, "revision": (await analyses.get(analysis_id))["revision"]}
    await commands.jobs.resume(run.job_id, review["revision"], "confirmed episode one in the inventory", analysis_ref=ref)
    result = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert result["state"] == "succeeded", result
    assert result["result"]["counts"]["verified"] == 2
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e02")]
    plan = await commands.db.fetchone("SELECT analysis_id,state FROM mw_plans WHERE kind='organize'")
    assert plan and plan["analysis_id"] != analysis_id
    assert (await drive.stat("binding", "received-e02")).parent_id != "root"
    assert (await drive.stat("binding", "existing")).parent_id == "season"


@pytest.mark.asyncio
async def test_inventory_resume_honors_its_confirmed_revision_until_execution(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    first, verified, run, review = await _held_by_a_renamed_season(commands, drive, runner, now, actor, item)
    assert verified["state"] == "succeeded", verified
    unrelated = dict(
        await commands.db.fetchone(
            "SELECT a.analysis_id,a.confirmed_revision AS revision FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?",
            (first.job_id,),
        )
    )
    with pytest.raises(MediaWorkflowError) as error:
        await commands.jobs.resume(run.job_id, review["revision"], "review of a different scan", analysis_ref=unrelated)
    assert error.value.code == "ANALYSIS_REVIEW_REQUIRED"
    analyses = AnalysisStore(commands.db, commands.jobs)
    analysis_id = review["result"]["analysis_id"]
    await correct(analyses, analysis_id, 1)
    ref = {"analysis_id": analysis_id, "revision": (await analyses.get(analysis_id))["revision"]}
    await commands.jobs.resume(run.job_id, review["revision"], "confirm episode", analysis_ref=ref)
    await correct(analyses, analysis_id, 2)
    stale = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert stale["state"] == "waiting_review" and stale["result"]["analysis_id"] == analysis_id, stale
    latest = {**ref, "revision": (await analyses.get(analysis_id))["revision"]}
    await commands.jobs.resume(run.job_id, stale["revision"], "confirm revised season", analysis_ref=latest)
    assert (await advance_job(runner, commands.jobs, run.job_id, now=now))["state"] == "succeeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("after_review", [False, True])
async def test_transfer_submission_keeps_frozen_assignments_across_interruption(strm_db, after_review):
    from services.media_workflows.subscriptions.checkpoints import subscription_step_key
    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim, _request, _transfer_worker
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, _ = strm_db
    drive = SubscriptionDrive({"first": ("Show.S01E01.1080p.mkv", (1,))})
    transfers, _ = _transfer_worker(db, secrets, drive, worker="test-submit")
    jobs = transfers.jobs
    claim = await _parent_claim(jobs, "interrupted-acquire", 1, "1080p")
    if after_review:
        await jobs.transition(claim, "waiting_review", {"outcome": "inventory_review_required"}, code="TRANSFER_VERIFICATION_FAILED")
        await jobs.resume(claim.job_id, (await jobs.get(claim.job_id))["revision"], "rescan")
        claim = await jobs.claim("resumed", jobs.clock(), 60_000)
    key = subscription_step_key("acquire", claim.attempt_no, (await jobs.execution_details(claim))["input"])
    await jobs.checkpoint(claim, key, {"state": "waiting", "assigned": [0], "attempted": [2], "children": {}})
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=jobs.clock())
    request = _request(drive, secret, "first", 1)
    (child,) = await transfers.submit(claim, (request,))
    assert await transfers.submit(claim, (request,)) == (child,)
    saved = json.loads((await db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (claim.job_id, key)))[0])
    assert saved.get("assigned") == [0] and saved.get("attempted") == [2], saved
    assert saved.get("dependency_job_ids") == [child], saved


async def enable_strm(strm_db, commands, drive, runner, item, output_root, **options):
    from application.usecases.media_workflows.strm import StrmHandlers
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    db, secrets, _ = strm_db
    store, grants = StrmStore(db), GrantService(db, secrets)
    writer = ArtifactWriter(db, commands.jobs, (output_root,), grants)
    generator = StrmGenerator(db, store, writer, grants, drive, analyses=AnalysisStore(db, commands.jobs))
    StrmHandlers(generator, StrmCleanup(db, writer, grants, drive), PlanStore(db), OutboxStore(db)).register(runner._registry)
    profile = await store.create(
        StrmProfile(name="TV", binding_id="binding", cloud_root_id="root", output_root=str(output_root), base_url="https://media.example.test", **options)
    )
    return await commands.update(
        operator(),
        item["subscription_id"],
        item["revision"],
        {"strm_profile_id": profile["profile_id"], "policy": {**item["policy"], "generate_strm": True}},
        "enable-strm",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("new_episode", [True, False])
async def test_raw_strm_delivery_across_inventory_review(strm_db, tmp_path, new_episode):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(
        commands, actor, {"mode": "explicit", "seasons": [1]}, {"quality": {"min_resolution": "1080p"}, "postprocess": {"notify": True}}
    )
    item = await enable_strm(strm_db, commands, drive, runner, item, tmp_path / "strm")
    drive.add(CloudEntry("binding", "unknown", "root", "Show.S01E01.mkv", False, 5, "a" * 40, None, 1))
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E02.1080p.mkv", False, 6, "b" * 40, None, 2))
    run = await commands.run(actor, item["subscription_id"], item["revision"], "raw-resume")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["result"]["committed_artifacts"] == 1, review
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
    del drive.entries["binding", "unknown"]
    if new_episode:
        drive.add(CloudEntry("binding", "replacement", "root", "Show.S01E01.1080p.mkv", False, 7, "c" * 40, None, 3))
    await commands.jobs.resume(run.job_id, review["revision"], "recheck the inventory")
    final = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert final["state"] == "succeeded", final
    assert final["result"]["committed_artifacts"] == 1 + int(new_episode)
    assert len(list((tmp_path / "strm").rglob("*.strm"))) == 1 + int(new_episode)
    notices = await commands.db.fetchall("SELECT json_extract(payload_json,'$.outcome') FROM mw_outbox WHERE job_id=? AND kind='notify'", (run.job_id,))
    assert [row[0] for row in notices] == ["updated"]


@pytest.mark.asyncio
async def test_organized_strm_requires_the_analysis_pinned_in_its_profile(strm_db, tmp_path):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    drive.add(CloudEntry("binding", "first", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    seed = await commands.run(actor, item["subscription_id"], item["revision"], "first-inventory")
    assert (await advance_job(runner, commands.jobs, seed.job_id, now=now))["state"] == "succeeded"
    pin = dict(await commands.db.fetchone("SELECT analysis_id,confirmed_revision AS revision FROM mw_analyses"))
    item = await enable_strm(strm_db, commands, drive, runner, item, tmp_path / "strm", mode="organized", analysis_ref=pin)
    drive.add(CloudEntry("binding", "second", "root", "Show.S01E02.1080p.mkv", False, 6, "b" * 40, None, 2))
    run = await commands.run(actor, item["subscription_id"], item["revision"], "pinned-delivery")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["result"]["outcome"] == "strm_analysis_review_required", review
    assert not list((tmp_path / "strm").rglob("*.strm"))
    ref = dict(
        await commands.db.fetchone(
            "SELECT a.analysis_id,a.confirmed_revision AS revision FROM mw_analyses a JOIN mw_jobs j USING(job_id) WHERE j.parent_job_id=?", (run.job_id,)
        )
    )
    await commands.jobs.resume(run.job_id, review["revision"], "approve the analysis covering both episodes", analysis_ref=ref)
    final = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert final["state"] == "succeeded" and final["result"]["committed_artifacts"] == 2, final
