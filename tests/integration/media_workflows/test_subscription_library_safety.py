"""Automatic subscription analysis preserves durable ownership and human corrections."""

import json

import pytest

from domain.media_workflows.library import CloudEntry
from services.media_workflows.stores.analysis import AnalysisStore
from tests.integration.media_workflows.test_native_workflow_parity import finish_or_review
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


async def start(strm_db, *, sources=None, policy=None):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources or {}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, policy or {})
    return commands, drive, runner, now, actor, item


async def analysis_child(commands, runner, now, parent_id):
    for _ in range(30):
        child = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind='library.analyze'", (parent_id,))
        if child:
            return await commands.jobs.get(child[0])
        worked = await runner.run_once()
        if not worked:
            now[0] += 5000
    pytest.fail("subscription did not create an analysis dependency")


@pytest.mark.asyncio
async def test_reserved_staging_subtree_never_satisfies_inventory(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db, sources={"e01": ("Show.S01E01.1080p.mkv", (1,))})
    drive.add(CloudEntry("binding", "staging", "root", "_mw_staging_other", True, 0, None, None, None))
    drive.add(CloudEntry("binding", "staged", "staging", "Show.S01E01.1080p.mkv", False, 100, "a" * 40, None, 1))
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "staging")
    result = await finish_or_review(runner, commands.jobs, receipt.job_id, now)
    assert result["state"] == "succeeded", result
    assert not await commands.db.fetchone("SELECT 1 FROM mw_episode_files WHERE file_id='staged'")
    assert [call for call in drive.calls if call[0] == "receive"]


@pytest.mark.asyncio
@pytest.mark.parametrize("decision,identity,season", [("manual", 99, 2), ("manual", 88, 1), ("ignored", None, 1), ("review", None, 1)])
async def test_automatic_scan_preserves_explicit_human_mapping(strm_db, decision, identity, season):
    commands, drive, runner, now, actor, item = await start(strm_db)
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 100, "a" * 40, None, 1))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "initial")
    assert (await finish_or_review(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    analyses = AnalysisStore(commands.db, commands.jobs)
    row = await commands.db.fetchone("SELECT analysis_id FROM mw_analyses")
    analysis = await analyses.get(row[0])
    match = next(row for row in (await analyses.list_files(row[0]))["items"] if row["file_id"] == "existing")
    canonical = {"media_type": "tv", "tmdb_id": identity, "title": "Show" if identity == 99 else "Other", "year": 2024} if identity else None
    async with commands.db.transaction() as tx:
        await analyses.correct_in(
            tx,
            analysis["analysis_id"],
            analysis["revision"],
            {"match_ids": [match["match_id"]]},
            decision=decision,
            canonical=canonical,
            episode_map={match["match_id"]: [{"season": season, "episode": 1}] if identity else []},
        )
    fixed = await analyses.get(analysis["analysis_id"])
    async with commands.db.transaction() as tx:
        await analyses.confirm_in(tx, fixed["analysis_id"], fixed["revision"])
    second = await commands.run(actor, item["subscription_id"], item["revision"], "after-correction")
    result = await finish_or_review(runner, commands.jobs, second.job_id, now)
    assert result["state"] == ("waiting_review" if decision == "review" else "succeeded"), result
    rows = await commands.db.fetchall("SELECT tmdb_id,season,episode FROM mw_episode_files WHERE file_id='existing'")
    assert [tuple(row) for row in rows] == ([(identity, season, 1)] if identity else [])
    assert not [call for call in drive.calls if call[0] in {"receive", "move"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["query", "canonical", "episodes", "verified_files", "snapshot_id"])
async def test_automatic_analysis_rejects_context_not_frozen_by_parent(strm_db, field):
    commands, drive, runner, now, actor, item = await start(strm_db)
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.mkv", False, 100, "a" * 40, None, 1))
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "context")
    child = await analysis_child(commands, runner, now, receipt.job_id)
    row = await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (child["job_id"],))
    body = json.loads(row[0])
    scope = body["subscription_context"]
    if field == "query":
        scope[field]["title"] = "Unrelated"
    elif field == "canonical":
        scope[field]["tmdb_id"] = 88
    elif field == "episodes":
        scope[field].append({"media_type": "tv", "tmdb_id": 88, "season": 1, "episode": 1})
    elif field == "verified_files":
        scope[field].append({"file_id": "forged", "episodes": []})
    else:
        body[field] = "unrelated-snapshot"
    await commands.db.execute("UPDATE mw_jobs SET input_json=? WHERE job_id=?", (json.dumps(body), child["job_id"]))
    await finish_or_review(runner, commands.jobs, receipt.job_id, now)
    completed = await commands.jobs.get(child["job_id"])
    assert completed["state"] == "failed", completed
    assert completed["error"]["code"] == "VALIDATION_ERROR"
    assert not await commands.db.fetchone("SELECT 1 FROM mw_analyses WHERE job_id=?", (child["job_id"],))


@pytest.mark.asyncio
async def test_cancelling_parent_stops_pending_scan(strm_db):
    commands, drive, runner, now, actor, item = await start(strm_db)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "cancel")
    assert await runner.run_once()
    parent = await commands.jobs.get(receipt.job_id)
    async with commands.db.transaction() as tx:
        await commands.jobs.cancel_in(tx, receipt.job_id, parent["revision"])
    assert await runner.run_once()
    child = await commands.db.fetchone("SELECT state FROM mw_jobs WHERE parent_job_id=?", (receipt.job_id,))
    assert child[0] == "cancelled"
    assert (await commands.jobs.get(receipt.job_id))["state"] == "cancelled"
    assert not [call for call in drive.calls if call[0] == "list"]


@pytest.mark.asyncio
async def test_inventory_retry_does_not_send_failure_notification(strm_db, monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError

    commands, _, runner, _, actor, item = await start(strm_db, policy={"postprocess": {"notify": True}})
    pipeline = runner._registry.handler("subscription.run").__self__

    async def unavailable(*args, **kwargs):
        raise MediaWorkflowError("INVENTORY_UNAVAILABLE", "temporary inventory read error", retryable=True)

    monkeypatch.setattr(pipeline.inventory, "inspect", unavailable)
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "retry")
    assert await runner.run_once()
    assert (await commands.jobs.get(receipt.job_id))["state"] == "waiting_retry"
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (receipt.job_id,))


@pytest.mark.asyncio
async def test_watchdog_failure_queues_one_notification(strm_db):
    commands, _, _, now, actor, item = await start(strm_db, policy={"postprocess": {"notify": True}})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "timeout")
    claim = await commands.jobs.claim("timeout-test", now[0], 100000)
    await commands.db.execute("UPDATE mw_job_attempts SET timeout_seconds=1 WHERE job_id=?", (receipt.job_id,))
    now[0] += 1001
    await commands.jobs.timeout(claim, now[0])
    assert (await commands.jobs.get(receipt.job_id))["state"] == "failed"
    notifications = await commands.db.fetchall("SELECT kind,payload_json FROM mw_outbox WHERE job_id=?", (receipt.job_id,))
    assert len(notifications) == 1 and notifications[0]["kind"] == "notify"
    assert json.loads(notifications[0]["payload_json"])["kind"] == "media.subscription.failed"
