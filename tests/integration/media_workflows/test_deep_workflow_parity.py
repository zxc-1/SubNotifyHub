"""Isolated behavioral probes for the second MediaHelp comparison audit."""

import json

import pytest

from domain.media_workflows.library import CloudEntry
from services.media_workflows.stores.analysis import AnalysisStore
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription
from tests.media_workflows_support import advance_job
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_db

strm_db = _strm_db


async def start(strm_db, *, policy=None, sources=None, selection=None):
    sources = {"e01": ("Show.S01E01.1080p.mkv", (1,))} if sources is None else sources
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, selection or {"mode": "explicit", "seasons": [1]}, policy or {})
    return commands, drive, runner, now, actor, item


async def wire_organizer(commands, drive, runner):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from application.usecases.media_workflows.previews import PlanBuilders
    from application.usecases.media_workflows.subscription_organizer import SubscriptionOrganizer
    from services.media_workflows.library.organizer import Organizer
    from services.media_workflows.library.planner import OrganizationPlanner
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.receipts import ReceiptStore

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


@pytest.mark.asyncio
@pytest.mark.parametrize("season", [0, 2])
async def test_unselected_season_in_target_does_not_block_selected_season(strm_db, season):
    commands, drive, runner, now, actor, item = await start(strm_db)
    drive.add(CloudEntry("binding", "unselected", "root", f"Show.S{season:02d}E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "unselected-season")
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    calls = [call for call in drive.calls if call[0] == "receive"]
    print(json.dumps({"case": "unselected_season", "season": season, "state": final["state"], "error": final["error"], "receives": calls}))
    assert final["state"] == "succeeded" and calls == [("receive", "e01")]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["transfer.execute", "plan.execute"])
async def test_cancel_parent_stops_queued_cloud_write(strm_db, kind):
    commands, drive, runner, now, actor, item = await start(strm_db, policy={"organize": kind == "plan.execute"})
    if kind == "plan.execute":
        await wire_organizer(commands, drive, runner)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "cancel-child")
    child = await advance_job(runner, commands.jobs, receipt.job_id, now=now, child_kind=kind)
    assert child["state"] == "queued"
    parent = await commands.jobs.get(receipt.job_id)
    await commands.jobs.cancel(receipt.job_id, parent["revision"])
    cancelled = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert cancelled["state"] == "cancelled"
    before = len(drive.calls)
    child_final = await advance_job(runner, commands.jobs, child["job_id"], now=now)
    new_writes = [call for call in drive.calls[before:] if call[0] in {"receive", "move", "rename", "mkdir"}]
    print(
        json.dumps(
            {"case": "cancel_child", "child_kind": kind, "parent": cancelled["state"], "child": child_final["state"], "new_writes_after_cancel": new_writes}
        )
    )
    assert new_writes == [] and child_final["state"] == "cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_both", [False, True])
@pytest.mark.parametrize("previous_attempt", [False, True])
async def test_cancel_shared_transfer_keeps_remaining_subscriber(strm_db, cancel_both, previous_attempt):
    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim, _request, _transfer_worker
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, _ = strm_db
    drive = SubscriptionDrive({"first": ("Show.S01E01.1080p.mkv", (1,))})
    transfers, runner = _transfer_worker(db, secrets, drive, worker="shared-cancel")
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=transfers.jobs.clock())
    first = await _parent_claim(transfers.jobs, "first", 1, "1080p")
    second = await _parent_claim(transfers.jobs, "second", 1, "1080p")
    if previous_attempt:
        await transfers.jobs.checkpoint(second, "acquire", {"state": "confirmed", "failed": 1})
        await transfers.jobs.finish(second, "failed", {})
        failed = await transfers.jobs.get(second.job_id)
        await transfers.jobs.retry(second.job_id, failed["revision"])
        second = await transfers.jobs.claim("second-retry", transfers.jobs.clock(), 60000)
    request = _request(drive, secret, "first", 1)
    (child,) = await transfers.submit(first, (request,))
    assert await transfers.submit(second, (request,)) == (child,)
    for parent in (first, second) if cancel_both else (first,):
        current = await transfers.jobs.get(parent.job_id)
        await transfers.jobs.cancel(parent.job_id, current["revision"])
    final = await advance_job(runner, transfers.jobs, child)
    assert final["state"] == ("cancelled" if cancel_both else "succeeded")
    assert len([call for call in drive.calls if call[0] == "receive"]) == (0 if cancel_both else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("delayed_visibility", [False, True])
async def test_cancel_inflight_transfer_settles_receipt_without_promoting(strm_db, monkeypatch, delayed_visibility):
    import asyncio

    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim, _request, _transfer_worker
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, _ = strm_db
    drive = SubscriptionDrive({"first": ("Show.S01E01.1080p.mkv", (1,))})
    transfers, runner = _transfer_worker(db, secrets, drive, worker="inflight-cancel")
    now = [transfers.jobs.clock()]
    transfers.jobs.clock = runner._clock = lambda: now[0]
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=transfers.jobs.clock())
    parent = await _parent_claim(transfers.jobs, "parent", 1, "1080p")
    request = _request(drive, secret, "first", 1)
    (child,) = await transfers.submit(parent, (request,))
    started, release = asyncio.Event(), asyncio.Event()
    receive = drive.receive_share_file

    async def delayed(*args):
        started.set()
        await release.wait()
        await receive(*args)
        if delayed_visibility:
            from domain.media_workflows.library import DirectoryPage

            drive.pages[args[0], args[-1], None] = DirectoryPage((), None, True)

    monkeypatch.setattr(drive, "receive_share_file", delayed)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        task = group.create_task(runner.run_once())
        await started.wait()
        current = await transfers.jobs.get(parent.job_id)
        await transfers.jobs.cancel(parent.job_id, current["revision"])
        release.set()
    assert task.result()
    await runner.wait_idle()
    if delayed_visibility:
        receipt = await transfers.receipts.get(request.operation_key)
        assert receipt["state"] == "dispatched"
        pending = await db.fetchone("SELECT state,cancel_requested_at_ms FROM mw_jobs WHERE job_id=?", (child,))
        assert pending["state"] == "reconciling" and pending["cancel_requested_at_ms"] is not None
        for _ in range(4):
            assert await runner.run_once(now[0])
            receipt = await transfers.receipts.get(request.operation_key)
            if receipt["state"] == "unknown":
                break
        assert receipt["state"] == "unknown"
        assert (await transfers.jobs.get(child))["state"] == "reconciling"
        assert len([call for call in drive.calls if call[0] == "receive"]) == 1
        assert not [call for call in drive.calls if call[0] == "move"]
        drive.pages.clear()
    final = await advance_job(runner, transfers.jobs, child, now=now)
    assert final["state"] == "cancelled"
    receipt = await transfers.receipts.get(request.operation_key)
    assert receipt["state"] == "confirmed"
    assert len([call for call in drive.calls if call[0] == "receive"]) == 1
    assert not [call for call in drive.calls if call[0] == "move"]


@pytest.mark.asyncio
async def test_subscription_cancel_detaches_shared_offline_job(strm_db):
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.stores.jobs import JobStore
    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim

    db, _, _ = strm_db
    jobs = JobStore(db)
    parent = await _parent_claim(jobs, "offline-parent", 1, "1080p")
    context = CommandContext("admin:test", "admin_api", "offline", "offline-trace", "native:test")
    child = await jobs.create(JobCommand("acquisition.offline", "hash", "offline-shared", {}, 1, "library:default", context))
    await jobs.checkpoint(parent, "offline_dependencies", {"dependency_job_ids": [child.job_id]})
    current = await jobs.get(parent.job_id)
    await jobs.cancel(parent.job_id, current["revision"])
    assert (await jobs.get(child.job_id))["state"] == "queued"


@pytest.mark.asyncio
async def test_cancelled_ancestor_rejects_new_descendant_after_plan_build(strm_db):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.stores.jobs import JobStore
    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim

    db, _, _ = strm_db
    jobs = JobStore(db)
    parent = await _parent_claim(jobs, "cancel-race", 1, "1080p")
    context = CommandContext("admin:test", "admin_api", "race", "race-trace", "native:test")
    build = await jobs.create(JobCommand("plan.build", "root", "build-race", {}, 1, "library:default", context, parent_job_id=parent.job_id))
    claim = await jobs.claim("builder", jobs.clock(), 60000)
    assert claim.job_id == build.job_id
    await jobs.finish(claim, "succeeded", {})
    current = await jobs.get(parent.job_id)
    await jobs.cancel(parent.job_id, current["revision"])
    with pytest.raises(MediaWorkflowError) as stopped:
        await jobs.create(JobCommand("plan.execute", "root", "execute-race", {}, 1, "library:default", context, parent_job_id=build.job_id))
    assert stopped.value.code == "LEASE_LOST"
    assert not await db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='plan.execute'")


async def correct(analyses, analysis_id, season):
    analysis = await analyses.get(analysis_id)
    match = next(row for row in (await analyses.list_files(analysis_id))["items"] if row["file_id"] == "existing")
    async with analyses.db.transaction() as tx:
        await analyses.correct_in(
            tx,
            analysis_id,
            analysis["revision"],
            {"match_ids": [match["match_id"]]},
            decision="manual",
            canonical={"media_type": "tv", "tmdb_id": 99, "title": "Show", "year": 2024},
            episode_map={match["match_id"]: [{"season": season, "episode": 1}]},
        )
    analysis = await analyses.get(analysis_id)
    async with analyses.db.transaction() as tx:
        await analyses.confirm_in(tx, analysis_id, analysis["revision"])


@pytest.mark.asyncio
async def test_latest_deliberate_correction_does_not_conflict_with_its_inherited_history(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    analyses = AnalysisStore(commands.db, commands.jobs)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "correction-first")
    assert (await advance_job(runner, commands.jobs, first.job_id, now=now))["state"] == "succeeded"
    a = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (first.job_id,))
    await correct(analyses, a[0], 2)
    second = await commands.run(actor, item["subscription_id"], item["revision"], "correction-second")
    assert (await advance_job(runner, commands.jobs, second.job_id, now=now))["state"] == "succeeded"
    b = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (second.job_id,))
    await correct(analyses, b[0], 1)
    third = await commands.run(actor, item["subscription_id"], item["revision"], "correction-third")
    final = await advance_job(runner, commands.jobs, third.job_id, now=now)
    if final["state"] == "waiting_review":
        c = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (third.job_id,))
        await correct(analyses, c[0], 1)
        fixed = await analyses.get(c[0])
        await commands.jobs.resume(
            third.job_id, final["revision"], "confirmed latest correction", analysis_ref={"analysis_id": c[0], "revision": fixed["revision"]}
        )
        resumed = await advance_job(runner, commands.jobs, third.job_id, now=now)
        assert resumed["state"] == "succeeded", resumed
        fourth = await commands.run(actor, item["subscription_id"], item["revision"], "correction-fourth")
        repeated = await advance_job(runner, commands.jobs, fourth.job_id, now=now)
    else:
        resumed = final
        fourth = await commands.run(actor, item["subscription_id"], item["revision"], "correction-fourth")
        repeated = await advance_job(runner, commands.jobs, fourth.job_id, now=now)
    print(
        json.dumps(
            {
                "case": "correction_history",
                "third": final["state"],
                "after_correction_and_resume": resumed["state"],
                "fourth": repeated["state"],
                "error": repeated["error"],
            }
        )
    )
    assert repeated["state"] == "succeeded"


@pytest.mark.asyncio
async def test_independent_corrections_require_explicit_resolution(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    analyses = AnalysisStore(commands.db, commands.jobs)
    refs = []
    for key in ("independent-a", "independent-b"):
        run = await commands.run(actor, item["subscription_id"], item["revision"], key)
        assert (await advance_job(runner, commands.jobs, run.job_id, now=now))["state"] == "succeeded"
        ref = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (run.job_id,))
        refs.append(ref[0])
    await correct(analyses, refs[0], 2)
    await correct(analyses, refs[1], 1)
    run = await commands.run(actor, item["subscription_id"], item["revision"], "independent-conflict")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review"
    ref = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (run.job_id,))
    await correct(analyses, ref[0], 1)
    fixed = await analyses.get(ref[0])
    await commands.jobs.resume(
        run.job_id, review["revision"], "resolve independent decisions", analysis_ref={"analysis_id": ref[0], "revision": fixed["revision"]}
    )
    assert (await advance_job(runner, commands.jobs, run.job_id, now=now))["state"] == "succeeded"
    next_run = await commands.run(actor, item["subscription_id"], item["revision"], "independent-resolved")
    assert (await advance_job(runner, commands.jobs, next_run.job_id, now=now))["state"] == "succeeded"


@pytest.mark.asyncio
async def test_explicit_retry_retries_a_definitively_failed_acquisition(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, drive, runner, now, actor, item = await start(strm_db)
    original = drive.receive_share_file
    attempts = []

    async def unavailable(*args, **kwargs):
        attempts.append("rejected")
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic source temporarily rejected")

    monkeypatch.setattr(drive, "receive_share_file", unavailable)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "retry-acquire")
    first = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert first["state"] == "failed" and first["error"]["code"] == "SHARE_ACCESS_REJECTED"
    monkeypatch.setattr(drive, "receive_share_file", original)
    await commands.jobs.retry(receipt.job_id, first["revision"])
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    successful_calls = [call for call in drive.calls if call[0] == "receive"]
    separate = await commands.run(actor, item["subscription_id"], item["revision"], "new-run-after-retry")
    separate_final = await advance_job(runner, commands.jobs, separate.job_id, now=now)
    assert separate_final["state"] == "succeeded"
    print(
        json.dumps(
            {
                "case": "retry_acquisition",
                "first": first["state"],
                "second": final["state"],
                "attempt_no": final["attempt_no"],
                "error": final["error"],
                "successful_receives_in_retry": successful_calls,
                "new_run": separate_final["state"],
            }
        )
    )
    assert final["state"] == "succeeded" and successful_calls == [("receive", "e01")]


@pytest.mark.asyncio
async def test_retry_preserves_confirmed_receive_before_failed_promotion(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, drive, runner, now, actor, item = await start(strm_db)
    transfers = runner._registry.handler("subscription.run").__self__.transfers
    promote = transfers._promote

    async def conflict(*args):
        raise MediaWorkflowError("PATH_CONFLICT", "Synthetic target unavailable")

    monkeypatch.setattr(transfers, "_promote", conflict)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "retry-promotion")
    first = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert first["state"] == "failed"
    monkeypatch.setattr(transfers, "_promote", promote)
    await commands.jobs.retry(receipt.job_id, first["revision"])
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert final["state"] == "succeeded", final
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01")]


@pytest.mark.asyncio
@pytest.mark.parametrize("organize", [False, True])
async def test_partial_retry_only_fetches_missing_episode(strm_db, monkeypatch, organize):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, drive, runner, now = await _wire_manual_subscription(
        strm_db, {"e01": ("Show.S01E01.1080p.mkv", (1,)), "e02": ("Show.S01E02.1080p.mkv", (2,))}, (-1, -1)
    )
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"organize": organize})
    if organize:
        await wire_organizer(commands, drive, runner)
    receive = drive.receive_share_file

    async def reject_second(binding, share, code, source, parent):
        if source == "e02":
            raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic second episode rejected")
        await receive(binding, share, code, source, parent)

    monkeypatch.setattr(drive, "receive_share_file", reject_second)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "partial-retry")
    first = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert first["state"] == "partial_success", first["result"]
    monkeypatch.setattr(drive, "receive_share_file", receive)
    await commands.jobs.retry(receipt.job_id, first["revision"])
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert final["state"] == "succeeded" and final["result"]["counts"]["verified"] == 2
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01"), ("receive", "e02")]
    if organize:
        assert {call[2] for call in drive.calls if call[0] == "rename"} == {"received-e01", "received-e02"}


@pytest.mark.asyncio
async def test_directory_explicit_id_keeps_same_year_conflict_gate_as_subscription():
    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name
    from services.media_workflows.search.normalizer import build_media_evidence
    from tests.unit.media_workflows.test_workflow_search_parity import query

    class Catalog:
        async def details(self, media_type, tmdb_id):
            if media_type == "tv":
                raise MediaWorkflowError("NOT_FOUND", "No TV identity in synthetic catalog")
            assert tmdb_id == 10378
            return {"id": 10378, "title": "Big Buck Bunny", "release_date": "2008-04-10"}

    name = "Alternate (2007) {tmdb-10378}.1080p.mkv"
    directory = await MediaMatcher(Catalog()).resolve(parse_media_name(name))
    subscription = build_media_evidence(name, query(), None, None)
    print(
        json.dumps(
            {
                "case": "directory_year_conflict",
                "directory_decision": directory.decision,
                "directory_canonical_year": directory.canonical["year"] if directory.canonical else None,
                "filename_year": directory.evidence.year,
                "subscription_matched": bool(subscription.episodes),
            }
        )
    )
    assert not subscription.episodes
    assert directory.decision != "auto"


@pytest.mark.parametrize("tags", ["{tmdb-10378} {tmdb-42}", "{tmdb-42} {tmdb-10378}"])
def test_multiple_conflicting_explicit_ids_are_not_accepted(tags):
    from domain.media_workflows.acquisition import SourceCandidate
    from domain.media_workflows.policies import QualityPolicy
    from services.media_workflows.search.normalizer import build_media_evidence
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates
    from tests.unit.media_workflows.test_workflow_search_parity import query

    request = query()
    name = f"Unrelated (2008) {tags}.1080p.mkv"
    evidence = build_media_evidence(name, request, None, None)
    source = SourceCandidate("file", "pan115", {"name": name}, None, evidence, 100, None, ())
    result = select_candidates(request, (source,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1)))[0]
    print(json.dumps({"case": "conflicting_id_tags", "tags": tags, "decision": result.decision, "reason": result.reason_code}))
    assert result.decision != "accepted"


@pytest.mark.asyncio
@pytest.mark.parametrize("file_year", [2024, 2025])
async def test_selected_season_accepts_its_catalog_air_year(strm_db, monkeypatch, file_year):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={}, selection={"mode": "explicit", "seasons": [2]})
    pipeline = runner._registry.handler("subscription.run").__self__

    async def details(media_type, tmdb_id):
        return {
            "id": 99,
            "name": "Show",
            "first_air_date": "2024-01-01",
            "status": "Returning Series",
            "seasons": [{"season_number": 1, "episode_count": 1, "air_date": "2024-01-01"}, {"season_number": 2, "episode_count": 1, "air_date": "2025-01-01"}],
        }

    async def season(tmdb_id, number):
        assert (tmdb_id, number) == (99, 2)
        return {"season_number": 2, "air_date": "2025-01-01", "episodes": [{"episode_number": 1, "air_date": "2025-01-01"}]}

    monkeypatch.setattr(pipeline.metadata, "details", details)
    monkeypatch.setattr(pipeline.metadata, "season", season)
    drive.add(CloudEntry("binding", "season-two", "root", f"Show.{file_year}.S02E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "season-year")
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    print(
        json.dumps(
            {
                "case": "season_air_year",
                "filename_year": file_year,
                "series_year": 2024,
                "selected_season_year": 2025,
                "state": final["state"],
                "verified": (final["result"] or {}).get("counts", {}).get("verified"),
                "error": final["error"],
            }
        )
    )
    assert final["state"] == "succeeded" and final["result"]["counts"]["verified"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("notify", [True, False])
async def test_partial_failure_with_existing_inventory_still_notifies(strm_db, monkeypatch, notify):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e02": ("Show.S01E02.1080p.mkv", (2,))}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {"postprocess": {"notify": notify, "emby_refresh": True}})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))

    async def reject(*args, **kwargs):
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic second episode rejected")

    monkeypatch.setattr(drive, "receive_share_file", reject)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "partial-failure")
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    rows = await commands.db.fetchall("SELECT kind,payload_json FROM mw_outbox WHERE job_id=?", (receipt.job_id,))
    notifications = [row for row in rows if row["kind"] == "notify"]
    print(
        json.dumps(
            {
                "case": "partial_failure_notification",
                "state": final["state"],
                "outcome": final["result"]["outcome"],
                "counts": final["result"]["counts"],
                "notifications": len(notifications),
            }
        )
    )
    assert final["state"] == "partial_success" and final["result"]["counts"]["failed"] == 1
    assert len(notifications) == int(notify)
    assert not [row for row in rows if row["kind"] == "emby.refresh"]
    if notify:
        from types import SimpleNamespace

        from services.media_workflows.delivery_format import format_media_delivery

        payload = json.loads(notifications[0]["payload_json"])
        formatted = format_media_delivery(SimpleNamespace(payload=payload, event_id="test", subscription_id=item["subscription_id"]))
        assert "部分失败" in formatted.title
    await commands.jobs.retry(receipt.job_id, final["revision"])
    again = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert again["state"] == "partial_success"
    rows = await commands.db.fetchall("SELECT kind FROM mw_outbox WHERE job_id=?", (receipt.job_id,))
    assert len([row for row in rows if row["kind"] == "notify"]) == 2 * int(notify)
    assert not [row for row in rows if row["kind"] == "emby.refresh"]


@pytest.mark.asyncio
async def test_unchanged_periodic_runs_have_reclaimable_superseded_automatic_snapshots(strm_db):
    from services.media_workflows.jobs.retention import RetentionService

    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    for number in range(4):
        receipt = await commands.run(actor, item["subscription_id"], item["revision"], f"unchanged-{number}")
        final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
        assert final["state"] == "succeeded"
        now[0] += 6 * 60 * 60 * 1000
    counts = {
        table: (await commands.db.fetchone(f"SELECT count(*) FROM {table}"))[0]
        for table in ("mw_snapshots", "mw_snapshot_entries", "mw_analyses", "mw_media_matches", "mw_episode_files")
    }
    retention = RetentionService(commands.db, clock=lambda: now[0] + 365 * 86_400_000)
    preview = await retention.preview()
    print(json.dumps({"case": "unchanged_scan_retention", "runs": 4, "counts": counts, "after_365_days_reclaimable": preview["counts"]}))
    assert counts["mw_episode_files"] == 1
    assert preview["counts"]["snapshots"] >= 3
    applied = await retention.apply(preview["digest"])
    assert applied["counts"] == preview["counts"]
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_analyses"))[0] == 1
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_media_matches"))[0] == 1
    from services.media_workflows.db import Db

    reopened = await Db.open(strm_db[2])
    try:
        assert await reopened.fetchall("PRAGMA foreign_key_check") == []
        assert (await reopened.fetchone("SELECT count(*) FROM mw_episode_files"))[0] == 1
    finally:
        await reopened.close()
    next_run = await commands.run(actor, item["subscription_id"], item["revision"], "after-maintenance")
    assert (await advance_job(runner, commands.jobs, next_run.job_id, now=now))["result"]["counts"]["verified"] == 1
    assert not [call for call in drive.calls if call[0] == "receive"]


@pytest.mark.asyncio
async def test_failed_scan_recovers_when_original_dependency_is_retried(strm_db):
    from domain.media_workflows.errors import MediaWorkflowError
    from domain.media_workflows.models import CommandContext, JobCommand

    commands, drive, runner, now, actor, item = await start(strm_db)
    drive.pages["binding", "root", None] = MediaWorkflowError("UPSTREAM_ERROR", "Synthetic unreadable inventory")
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "resume-scan")
    first = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    assert first["state"] == "waiting_review"
    del drive.pages["binding", "root", None]
    context = CommandContext("admin:audit", "admin_api", "audit-request", "audit-trace", "native:audit")
    scan = await commands.jobs.create(
        JobCommand(
            "library.scan", "root", "manual-recovery-scan", {"binding_id": "binding", "root_id": "root", "recursive": True}, 1, item["owner_key"], context
        )
    )
    scanned = await advance_job(runner, commands.jobs, scan.job_id, now=now)
    assert scanned["state"] == "succeeded"
    analysis = await commands.jobs.create(
        JobCommand(
            "library.analyze",
            "root",
            "manual-recovery-analysis",
            {"snapshot_id": scanned["result"]["snapshot_id"], "mode": "raw"},
            1,
            item["owner_key"],
            context,
        )
    )
    analyzed = await advance_job(runner, commands.jobs, analysis.job_id, now=now)
    assert analyzed["state"] == "succeeded"
    store = AnalysisStore(commands.db, commands.jobs)
    review = await store.get(analyzed["result"]["analysis_id"])
    ref = {"analysis_id": review["analysis_id"], "revision": review["revision"]}
    async with commands.db.transaction() as tx:
        await store.confirm_in(tx, ref["analysis_id"], ref["revision"])
    await commands.jobs.resume(receipt.job_id, first["revision"], "directory accessible and fresh analysis confirmed", analysis_ref=ref)
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    dependency = await commands.jobs.get(first["result"]["dependency_job_ids"][0])
    await commands.jobs.retry(dependency["job_id"], dependency["revision"])
    original_scan = await advance_job(runner, commands.jobs, dependency["job_id"], now=now)
    assert original_scan["state"] == "succeeded", original_scan
    await commands.jobs.resume(receipt.job_id, final["revision"], "original scan dependency recovered")
    recovered = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    print(
        json.dumps(
            {
                "case": "resume_scan_failure",
                "first": first["state"],
                "new_analysis_only": final["state"],
                "fresh_scan": scanned["state"],
                "retry_original_dependency": recovered["state"],
                "error": recovered["error"],
            }
        )
    )
    assert recovered["state"] == "succeeded"


@pytest.mark.asyncio
async def test_transient_scan_retry_validates_its_successful_snapshot(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, drive, runner, now, actor, item = await start(strm_db)
    original = drive.list_page
    reads = 0

    async def flaky(binding_id, parent_id, cursor, limit):
        nonlocal reads
        reads += 1
        if reads == 1:
            raise MediaWorkflowError("UPSTREAM_ERROR", "Synthetic transient listing failure", retryable=True)
        return await original(binding_id, parent_id, cursor, limit)

    monkeypatch.setattr(drive, "list_page", flaky)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "automatic-scan-retry")
    final = await advance_job(runner, commands.jobs, receipt.job_id, now=now)
    children = await commands.db.fetchall(
        "SELECT job_id,kind,state,error_code,attempt_no FROM mw_jobs WHERE parent_job_id=? ORDER BY created_at_ms,job_id", (receipt.job_id,)
    )
    snapshots = await commands.db.fetchall(
        "SELECT s.snapshot_id,s.state,j.state AS job_state,j.attempt_no FROM mw_snapshots s JOIN mw_jobs j ON j.job_id=s.job_id WHERE j.parent_job_id=?",
        (receipt.job_id,),
    )
    print(
        json.dumps(
            {
                "case": "transient_scan_retry",
                "parent": final["state"],
                "error": final["error"],
                "children": [dict(row) for row in children],
                "snapshots": [dict(row) for row in snapshots],
            }
        )
    )
    assert final["state"] == "succeeded"
