"""Follow-up probes for cross-attempt and historical evidence boundaries."""

import json
from dataclasses import asdict, replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, EpisodeKey, MediaEvidence
from domain.media_workflows.models import CommandContext, JobCommand
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery, SearchResult, SourceOutcome
from integrations.media_workflows.manual_search import ManualSource
from services.media_workflows.jobs.retention import RetentionService
from services.media_workflows.stores.analysis import AnalysisStore
from tests.integration.media_workflows.test_deep_workflow_parity import correct, start
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription
from tests.media_workflows_support import advance_job
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_db

strm_db = _strm_db


async def analysis_for(commands, job_id):
    row = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id WHERE j.parent_job_id=?", (job_id,))
    return row[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["discovery", "expansion"])
async def test_explicit_retry_rechecks_failed_search_reads(strm_db, monkeypatch, failure):
    commands, drive, runner, now, actor, item = await start(strm_db)
    pipeline = runner._registry.handler("subscription.run").__self__
    calls = []
    if failure == "discovery":
        original = ManualSource.discover

        async def flaky(self, *args, **kwargs):
            calls.append("read")
            if len(calls) == 1:
                return SourceOutcome("manual", "failed", (), 1, 0, False, "UPSTREAM_ERROR", None, {})
            return await original(self, *args, **kwargs)

        monkeypatch.setattr(ManualSource, "discover", flaky)
    else:
        original = pipeline.search.expand_share

        async def flaky(*args, **kwargs):
            calls.append("read")
            if len(calls) == 1:
                raise MediaWorkflowError("UPSTREAM_ERROR", "Synthetic share listing unavailable", retryable=True)
            return await original(*args, **kwargs)

        pipeline.search.expand_share = flaky
    run = await commands.run(actor, item["subscription_id"], item["revision"], "retry-search")
    first = await advance_job(runner, commands.jobs, run.job_id, now=now)
    if failure == "discovery":
        # 唯一的来源没答上来：这一轮算失败，显式重试再读一次
        assert first["state"] == "failed" and first["error"]["code"] == "SEARCH_INCOMPLETE", first
        await commands.jobs.retry(run.job_id, first["revision"])
        recovered = await advance_job(runner, commands.jobs, run.job_id, now=now)
    else:
        # 搜到了但分享没列出来：这一轮照常结束、带一条提醒，下一轮再读
        assert first["state"] == "succeeded" and first["result"]["warnings"] == [{"code": "SEARCH_INCOMPLETE"}], first
        assert not [call for call in drive.calls if call[0] == "receive"]
        current = await commands.get(actor, item["subscription_id"])
        again = await commands.run(actor, item["subscription_id"], current["revision"], "next-round")
        recovered = await advance_job(runner, commands.jobs, again.job_id, now=now)
    assert recovered["state"] == "succeeded", recovered
    assert calls == ["read", "read"]
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01")]


@pytest.mark.asyncio
async def test_failed_exclusive_child_cannot_retry_after_parent_cancel(strm_db, monkeypatch):
    commands, drive, runner, now, actor, item = await start(strm_db)

    async def unavailable(*args, **kwargs):
        raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "Synthetic definitive rejection")

    monkeypatch.setattr(drive, "receive_share_file", unavailable)
    run = await commands.run(actor, item["subscription_id"], item["revision"], "cancel-failed-child")
    child = await advance_job(runner, commands.jobs, run.job_id, now=now, child_kind="transfer.execute")
    assert await runner.run_once()
    child = await commands.jobs.get(child["job_id"])
    assert child["state"] == "failed"
    parent = await commands.jobs.get(run.job_id)
    await commands.jobs.cancel(run.job_id, parent["revision"])
    stopped = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert stopped["state"] == "cancelled"
    with pytest.raises(MediaWorkflowError) as rejected:
        await commands.jobs.retry(child["job_id"], child["revision"])
    assert rejected.value.code == "INVALID_STATE"
    assert not (await commands.jobs.get(child["job_id"]))["actions"]["retry"]


@pytest.mark.asyncio
@pytest.mark.parametrize("edit_inherited", [False, True])
async def test_legacy_inheritance_does_not_resurrect_an_obsolete_decision(strm_db, edit_inherited):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    analyses = AnalysisStore(commands.db, commands.jobs)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "legacy-first")
    assert (await advance_job(runner, commands.jobs, first.job_id, now=now))["state"] == "succeeded"
    first_id = await analysis_for(commands, first.job_id)
    await correct(analyses, first_id, 2)
    second = await commands.run(actor, item["subscription_id"], item["revision"], "legacy-inherited")
    assert (await advance_job(runner, commands.jobs, second.job_id, now=now))["state"] == "succeeded"
    second_id = await analysis_for(commands, second.job_id)
    # Reproduce persisted pre-lineage JSON without replacing the analyzer or correction logic.
    for analysis_id in (first_id, second_id):
        match = (await analyses.list_files(analysis_id))["items"][0]
        evidence = match["evidence"]
        evidence["correction"] = {key: evidence["correction"][key] for key in ("decision", "episodes")}
        await commands.db.execute("UPDATE mw_media_matches SET evidence_json=? WHERE match_id=?", (json.dumps(evidence), match["match_id"]))
    await correct(analyses, second_id if edit_inherited else first_id, 1)
    third = await commands.run(actor, item["subscription_id"], item["revision"], "legacy-corrected")
    current = await advance_job(runner, commands.jobs, third.job_id, now=now)
    assert current["state"] == "succeeded", current
    fourth = await commands.run(actor, item["subscription_id"], item["revision"], "legacy-next")
    assert (await advance_job(runner, commands.jobs, fourth.job_id, now=now))["state"] == "succeeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("updated_folder", ["Other {tmdb-100}", "Show (1999) {tmdb-99}", "Show {tmdb-99} {tmdb-100}"])
async def test_new_parent_identity_conflict_invalidates_automatic_verified_evidence(strm_db, updated_folder):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    folder = CloudEntry("binding", "series", "root", "Show {tmdb-99}", True, 0, None, None, 1)
    drive.add(folder)
    drive.add(CloudEntry("binding", "existing", "series", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "verified-parent")
    assert (await advance_job(runner, commands.jobs, first.job_id, now=now))["state"] == "succeeded"
    drive.add(replace(folder, name=updated_folder))
    second = await commands.run(actor, item["subscription_id"], item["revision"], "changed-parent")
    review = await advance_job(runner, commands.jobs, second.job_id, now=now)
    assert review["state"] == "waiting_review", review
    assert not [call for call in drive.calls if call[0] == "receive"]


@pytest.mark.asyncio
async def test_renaming_season_directory_rechecks_loose_episode_number(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db)
    series = CloudEntry("binding", "series", "root", "Show {tmdb-99}", True, 0, None, None, 1)
    folder = CloudEntry("binding", "season", "series", "Season 1", True, 0, None, None, 1)
    drive.add(series)
    drive.add(folder)
    drive.add(CloudEntry("binding", "existing", "season", "E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first-season")
    assert (await advance_job(runner, commands.jobs, first.job_id, now=now))["state"] == "succeeded"
    assert not [call for call in drive.calls if call[0] == "receive"]
    drive.add(replace(folder, name="Season 2"))
    second = await commands.run(actor, item["subscription_id"], item["revision"], "changed-season")
    review = await advance_job(runner, commands.jobs, second.job_id, now=now)
    assert review["state"] == "waiting_review" and review["error"]["code"] == "ANALYSIS_REVIEW_REQUIRED"
    analyses = AnalysisStore(commands.db, commands.jobs)
    ref = await analysis_for(commands, second.job_id)
    await correct(analyses, ref, 2)
    await commands.jobs.resume(
        second.job_id, review["revision"], "confirm the changed season", analysis_ref={"analysis_id": ref, "revision": (await analyses.get(ref))["revision"]}
    )
    result = await advance_job(runner, commands.jobs, second.job_id, now=now)
    assert result["state"] == "succeeded", result
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01")]


@pytest.mark.asyncio
async def test_retry_attaches_to_queued_transfer_from_prior_attempt(strm_db):
    from tests.integration.media_workflows.test_subscription_crash_recovery import _parent_claim, _request, _transfer_worker
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, _ = strm_db
    drive = SubscriptionDrive({"first": ("Show.S01E01.1080p.mkv", (1,))})
    transfers, runner = _transfer_worker(db, secrets, drive, worker="pending")
    jobs = transfers.jobs
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=jobs.clock())
    parent = await _parent_claim(jobs, "queued-retry", 1, "1080p")
    request = _request(drive, secret, "first", 1)
    (child,) = await transfers.submit(parent, (request,))
    assert not await db.fetchall("SELECT 1 FROM mw_operation_receipts")
    await jobs.transition(parent, "waiting_retry", available_at_ms=jobs.clock(), code="UPSTREAM_ERROR", new_attempt=True)
    await jobs.reprioritize(parent.job_id, (await jobs.get(parent.job_id))["revision"], 100)
    retry = await jobs.claim("retry", jobs.clock(), 60_000)
    assert retry.job_id == parent.job_id and retry.attempt_no == 2
    (attached,) = await transfers.submit(retry, (replace(request, operation_key="receive-first-attempt-2"),))
    assert attached == child
    assert (await advance_job(runner, jobs, attached))["state"] == "succeeded"
    assert (await db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='transfer.execute'"))[0] == 1
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "first")]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["failed", "partial_success"])
async def test_retention_keeps_snapshot_for_retryable_library_analysis(strm_db, state):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.mkv", False, 5, "a" * 40, None, 1))
    db, jobs = commands.db, commands.jobs
    snapshots = []
    for idx in range(3):
        sub = await commands.run(actor, item["subscription_id"], item["revision"], f"history-{idx}")
        assert (await advance_job(runner, jobs, sub.job_id, now=now))["state"] == "succeeded"
        aid = await analysis_for(commands, sub.job_id)
        snapshots.append((await db.fetchone("SELECT snapshot_id FROM mw_analyses WHERE analysis_id=?", (aid,)))[0])
        now[0] += 60_000
    context = CommandContext("admin:test", "admin_api", "retry-analysis", "trace", "native:test")
    child = await jobs.create(
        JobCommand("library.analyze", snapshots[0], "blocked", {"snapshot_id": snapshots[0], "mode": "raw"}, 1, "library:default", context)
    )
    claim = await jobs.claim("before-maintenance", now[0], 60_000)
    assert claim.job_id == child.job_id
    await jobs.transition(claim, state, code="UPSTREAM_ERROR")
    maintenance = RetentionService(db, clock=lambda: now[0] + 365 * 86_400_000)
    await maintenance.apply((await maintenance.preview())["digest"])
    assert not await db.fetchone("SELECT 1 FROM mw_snapshots WHERE snapshot_id=?", (snapshots[1],))
    await jobs.retry(child.job_id, (await jobs.get(child.job_id))["revision"])
    retried = await advance_job(runner, jobs, child.job_id, now=now)
    assert retried["state"] == "succeeded", retried
    assert await db.fetchall("PRAGMA foreign_key_check") == []


@pytest.mark.asyncio
async def test_ignore_after_fresh_review_removes_stale_verified_mapping(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db)
    folder = CloudEntry("binding", "series", "root", "Show {tmdb-99}", True, 0, None, None, 1)
    drive.add(folder)
    drive.add(CloudEntry("binding", "existing", "series", "Show.S01E01.mkv", False, 5, "a" * 40, None, 1))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "before-ignore")
    assert (await advance_job(runner, commands.jobs, first.job_id, now=now))["state"] == "succeeded"
    drive.add(replace(folder, name="Other {tmdb-100}"))
    second = await commands.run(actor, item["subscription_id"], item["revision"], "ignore-wrong-show")
    review = await advance_job(runner, commands.jobs, second.job_id, now=now)
    assert review["state"] == "waiting_review"
    analyses = AnalysisStore(commands.db, commands.jobs)
    ref = await analysis_for(commands, second.job_id)
    match = next(row for row in (await analyses.list_files(ref))["items"] if row["file_id"] == "existing")
    async with commands.db.transaction() as tx:
        fixed = await analyses.correct_in(tx, ref, 1, {"match_ids": [match["match_id"]]}, decision="ignored", canonical=None, episode_map={})
        await analyses.confirm_in(tx, ref, fixed["revision"])
    await commands.jobs.resume(second.job_id, review["revision"], "ignore the other series", analysis_ref={"analysis_id": ref, "revision": fixed["revision"]})
    result = await advance_job(runner, commands.jobs, second.job_id, now=now)
    assert result["state"] == "succeeded", result
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01")]
    assert not await commands.db.fetchone("SELECT 1 FROM mw_episode_files WHERE file_id='existing'")


@pytest.mark.asyncio
async def test_search_identity_first_frozen_on_retry_survives_a_later_retry(strm_db):
    from services.media_workflows.config import MediaConfig
    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.search.checkpoints import SearchCheckpoints
    from services.media_workflows.stores.jobs import JobStore

    db, secrets, _ = strm_db
    jobs = JobStore(db)
    context = CommandContext("admin:test", "admin_api", "late-query", "trace", "native:test")
    job = await jobs.create(JobCommand("subscription.search", "subject", "late-query", {}, 1, "library:default", context))
    query = SearchQuery("tv", 99, "Show", None, None, (1,), (), (), (), (), ("share",), False)
    enriched, deadlines = [], []
    ticks = [1000]

    async def enrich(value):
        enriched.append(value)
        if len(enriched) == 1:
            raise MediaWorkflowError("UPSTREAM_ERROR", "Synthetic catalog read failed")
        return replace(value, aliases=(f"catalog-version-{len(enriched)}",))

    for attempt in (1, 2, 3):
        claim = await jobs.claim("worker", jobs.clock(), 60000)
        assert claim.job_id == job.job_id
        execution = JobExecution(claim, await jobs.execution_details(claim), jobs, context, "span")
        checkpoint = SearchCheckpoints(execution, db, secrets, MediaConfig())
        if attempt == 1:
            with pytest.raises(MediaWorkflowError, match="Synthetic catalog"):
                await checkpoint.query(query, enrich, lambda: ticks[0])
        else:
            frozen, deadline = await checkpoint.query(query, enrich, lambda: ticks[0])
            deadlines.append(deadline)
            assert frozen.aliases == ("catalog-version-2",)
        if attempt < 3:
            await jobs.transition(claim, "failed", code="UPSTREAM_ERROR")
            await jobs.retry(job.job_id, (await jobs.get(job.job_id))["revision"])
            ticks[0] += 100_000
    assert len(enriched) == 2 and deadlines[1] - deadlines[0] == 100_000


@pytest.mark.asyncio
async def test_editing_legacy_copy_does_not_supersede_independent_post_upgrade_edit(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={})
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 5, "a" * 40, None, 1))
    analyses = AnalysisStore(commands.db, commands.jobs)

    async def cycle(key):
        run = await commands.run(actor, item["subscription_id"], item["revision"], key)
        return await advance_job(runner, commands.jobs, run.job_id, now=now)

    independent = await cycle("independent-snapshot")
    seed = await cycle("legacy-seed")
    await correct(analyses, await analysis_for(commands, seed["job_id"]), 2)
    copy = await cycle("legacy-copy")
    copy_id = await analysis_for(commands, copy["job_id"])
    for job in (seed, copy):
        await commands.db.execute(
            """UPDATE mw_media_matches SET evidence_json=json_remove(evidence_json,
              '$.correction.id','$.correction.supersedes','$.correction.sources','$.correction.inherited') WHERE analysis_id=?""",
            (await analysis_for(commands, job["job_id"]),),
        )
    await correct(analyses, await analysis_for(commands, independent["job_id"]), 2)
    await correct(analyses, copy_id, 1)
    assert (await cycle("independent-decision-preserved"))["state"] == "waiting_review"


@pytest.mark.asyncio
async def test_multi_episode_file_keeps_covering_an_explicit_single_episode(strm_db):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(
        commands, actor, {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 1, "max_episode": 1}}}, {}
    )
    drive.add(CloudEntry("binding", "double", "root", "Show.S01E01-E02.1080p.mkv", False, 5, "a" * 40, None, 1))
    for key in ("initial-pack", "verified-pack"):
        run = await commands.run(actor, item["subscription_id"], item["revision"], key)
        assert (await advance_job(runner, commands.jobs, run.job_id, now=now))["state"] == "succeeded"
        entries = await commands.db.fetchall("SELECT episode FROM mw_episode_files WHERE file_id='double' ORDER BY episode")
        assert [row[0] for row in entries] == [1, 2]


@pytest.mark.asyncio
async def test_complete_provider_evidence_survives_another_providers_retry(strm_db):
    from services.media_workflows.config import MediaConfig
    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.search.checkpoints import SearchCheckpoints
    from services.media_workflows.stores.jobs import JobStore

    db, secrets, _ = strm_db
    jobs = JobStore(db)
    context = CommandContext("admin:test", "admin_api", "two-sources", "trace", "native:test")
    job = await jobs.create(JobCommand("subscription.search", "subject", "two-sources", {}, 1, "library:default", context))

    async def acquire():
        claim = await jobs.claim("worker", jobs.clock(), 60_000)
        execution = JobExecution(claim, await jobs.execution_details(claim), jobs, context, "span")
        return claim, SearchCheckpoints(execution, db, secrets, MediaConfig())

    claim, first = await acquire()
    complete = SourceOutcome("manual", "success", (), 3, 0, False, None, None, {})
    await first.finish(1, complete, False)
    await first.finish(2, SourceOutcome("pansou", "failed", (), 1, 0, False, "UPSTREAM_ERROR", None, {}), False)
    await jobs.transition(claim, "partial_success")
    await jobs.retry(job.job_id, (await jobs.get(job.job_id))["revision"])
    _, retry = await acquire()
    assert await retry.restore(1, "manual") == complete
    assert await retry.restore(2, "pansou") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("acknowledged", [False, True])
async def test_interrupted_retry_recovers_current_discovery_before_selection(strm_db, acknowledged):
    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.stores.receipts import ReceiptStore

    commands, _, runner, now, actor, item = await start(strm_db)
    jobs, db = commands.jobs, commands.db
    pipeline = runner._registry.handler("subscription.run").__self__
    run = await commands.run(actor, item["subscription_id"], item["revision"], "interrupted-retry")
    first = await jobs.claim("first", now[0], 60000)
    assert first.job_id == run.job_id
    await jobs.checkpoint(first, "metadata", await pipeline._metadata(item))
    first_search = SearchResult((), "failed", (), False)
    await jobs.checkpoint(first, "search", {"state": "confirmed", "discovery": asdict(first_search)})
    await jobs.checkpoint(first, "select", {"state": "confirmed", "search": {"search_status": "failed", "selection_status": "partial"}})
    await jobs.transition(first, "failed", code="SEARCH_INCOMPLETE")
    await jobs.retry(run.job_id, (await jobs.get(run.job_id))["revision"])
    second = await jobs.claim("second", now[0], 60000)
    assert second.attempt_no == 2
    receipts = ReceiptStore(db, jobs)
    hit = ResourceHit(
        "current",
        "share",
        "ready" if acknowledged else "locked",
        "pan115",
        {"resource_id": "current"},
        None,
        MediaEvidence("Show", 2024, (EpisodeKey("tv", 99, 1, 1),), {}, 1, ()),
        99,
        "tv",
        (ResourceProvenance("dian115", None, None, None, None, None),),
    )
    found = SearchResult((hit,), "partial", (), True)
    execution = JobExecution(second, await jobs.execution_details(second), jobs, actor, "span")
    await pipeline._save(execution, "search", {"discovery": asdict(found)})
    async with db.transaction() as tx:
        await jobs.checkpoint_in(tx, second, "fixture-unlock", {"state": "running"})
        await receipts.prepare_in(tx, "fixture-unlock", run.job_id, "fixture-unlock", "resource.unlock", {"resource": hit.hit_id}, "digest")
    await receipts.mark_dispatched(second, "fixture-unlock")
    if acknowledged:
        await receipts.confirm(second, "fixture-unlock", {"resource": hit.hit_id})
    await jobs.transition(second, "reconciling")
    checked = []

    async def read_back(execution, locked, config, query):
        checked.append(locked.hit_id)
        await receipts.confirm(execution.claim, "fixture-unlock", {"resource": locked.hit_id})
        return replace(locked, access_state="ready")

    pipeline.reconcile_unlock = read_back
    assert await runner.run_once(now[0])
    resumed = await jobs.get(run.job_id)
    assert resumed["state"] == "queued", resumed
    assert checked == ([] if acknowledged else ["current"])
    assert (await receipts.get("fixture-unlock"))["state"] == "confirmed"


@pytest.mark.asyncio
async def test_a_same_title_file_without_an_episode_is_ignored_instead_of_holding_the_run(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db)
    drive.add(CloudEntry("binding", "extra", "root", "Show.mkv", False, 5, "b" * 40, None, 1))
    run = await commands.run(actor, item["subscription_id"], item["revision"], "with-extra")
    done = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert done["state"] == "succeeded", done
    assert [call for call in drive.calls if call[0] == "receive"] == [("receive", "e01")]
    analyses = AnalysisStore(commands.db, commands.jobs)
    page = await analyses.list_files(await analysis_for(commands, run.job_id), limit=50)
    (extra,) = [row for row in page["items"] if row["file_id"] == "extra"]
    assert extra["decision"] == "ignored" and extra["evidence"]["reasons"] == ["SUBSCRIPTION_EPISODE_UNRECOGNIZED"]
    # 下一轮照常跑，不会因为这个文件停在待确认
    second = await commands.run(actor, item["subscription_id"], (await commands.get(actor, item["subscription_id"]))["revision"], "again")
    assert (await advance_job(runner, commands.jobs, second.job_id, now=now))["state"] == "succeeded"
