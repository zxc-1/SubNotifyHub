import json
from types import SimpleNamespace

import pytest

from application.usecases.media_workflows.transfer_jobs import record_inventory_file
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, EpisodeKey
from integrations.media_workflows.postprocess import EmbyRefreshAdapter, NativeNotificationAdapter
from notifier.tracked_delivery import TrackedDelivery
from tests.integration.media_workflows.test_deep_workflow_parity import wire_organizer
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_delivery_recovery import enable_strm
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _wire_manual_subscription
from tests.media_workflows_support import advance_job, build_test_app
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


def notification_settings():
    return SimpleNamespace(NOTIFIER_TYPES="telegram", TG_CHAT_ID="-42")


async def setup_run(strm_db, sources, count, **policy):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,) * count)
    pipeline = runner._registry.handler("subscription.run").__self__
    adapter = NativeNotificationAdapter(TrackedDelivery(notification_settings), EmbyRefreshAdapter(notification_settings))
    pipeline.outbox.prepare = adapter.prepare
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {"postprocess": {"notify": True}, **policy})
    return commands, drive, runner, now, item


async def notice(db, job_id, index=-1):
    rows = await db.fetchall("SELECT payload_json FROM mw_outbox WHERE job_id=? AND kind='notify' ORDER BY source_event_id", (job_id,))
    plan = json.loads(rows[index][0])["plan"]
    assert plan and plan["parts"]
    return "\n".join(part["text"] for part in plan["parts"]).replace("\u200b", "")


@pytest.mark.asyncio
async def test_received_multiepisode_file_and_strm_counts_in_prepared_notice(strm_db, tmp_path):
    commands, drive, runner, now, item = await setup_run(strm_db, {"pack": ("Show.S01E02-E03.1080p.mkv", (2, 3))}, 3)
    drive.add(CloudEntry("binding", "existing", "root", "Show.S01E01.1080p.mkv", False, 11, "a" * 40, None, 1))
    item = await enable_strm(strm_db, commands, drive, runner, item, tmp_path / "output")
    run = await commands.run(operator(), item["subscription_id"], item["revision"], "one-file")
    final = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert final["state"] == "succeeded" and final["result"]["counts"]["verified"] == 3, final
    assert len(list((tmp_path / "output").rglob("*.strm"))) == 2
    text = await notice(commands.db, run.job_id)
    assert "新保存文件 1 个（5 B）" in text and "S01E02-S01E03" in text and "S01E01" not in text
    assert "已核验 3" in text and "STRM 更新 2" in text and "发现资源 1" in text
    rerun = await commands.run(operator(), item["subscription_id"], item["revision"], "same-inventory")
    assert (await advance_job(runner, commands.jobs, rerun.job_id, now=now))["state"] == "succeeded"
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (rerun.job_id,))


@pytest.mark.asyncio
@pytest.mark.parametrize("first_file_restored_externally", [False, True])
async def test_partial_failure_and_retry_report_only_each_attempts_own_files(strm_db, monkeypatch, first_file_restored_externally):
    sources = {"first": ("Show.S01E01.mkv", (1,)), "second": ("Show.S01E02.mkv", (2,))}
    commands, drive, runner, now, item = await setup_run(strm_db, sources, 2)
    receive = drive.receive_share_file

    async def fail_second(binding, share, code, file_id, parent):
        if file_id == "second":
            raise MediaWorkflowError("SHARE_ACCESS_REJECTED", "fixture private detail")
        await receive(binding, share, code, file_id, parent)

    monkeypatch.setattr(drive, "receive_share_file", fail_second)
    run = await commands.run(operator(), item["subscription_id"], item["revision"], "partial")
    partial = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert partial["state"] == "partial_success", partial
    first = await notice(commands.db, run.job_id)
    assert "订阅部分失败" in first and "SHARE_ACCESS_REJECTED" in first and "fixture" not in first
    assert "新保存文件 1 个（5 B）" in first and "S01E01" in first and "S01E02" not in first
    monkeypatch.setattr(drive, "receive_share_file", receive)
    if first_file_restored_externally:
        previously_delivered = drive.entries.pop(("binding", "received-first"))
    await commands.jobs.retry(run.job_id, partial["revision"])
    if first_file_restored_externally:
        await advance_job(runner, commands.jobs, run.job_id, now=now, child_kind="transfer.execute")
        drive.add(previously_delivered)
        async with commands.db.transaction() as tx:
            await record_inventory_file(tx, previously_delivered, (EpisodeKey("tv", 99, 1, 1),), now[0])
    assert (await advance_job(runner, commands.jobs, run.job_id, now=now))["state"] == "succeeded"
    second = await notice(commands.db, run.job_id)
    assert "新保存文件 1 个（5 B）" in second and "S01E02" in second and "S01E01" not in second
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_outbox WHERE job_id=? AND kind='notify'", (run.job_id,)))[0] == 2


@pytest.mark.asyncio
async def test_review_notice_attributes_external_file_and_earlier_strm_writes(strm_db, tmp_path):
    commands, drive, runner, now, item = await setup_run(strm_db, {"acquired": ("Show.S01E02.1080p.mkv", (2,))}, 3, quality={"min_resolution": "1080p"})
    drive.add(CloudEntry("binding", "unknown", "root", "Show.S01E01.mkv", False, 7, "a" * 40, None, 1))
    drive.add(CloudEntry("binding", "third", "root", "Show.S01E03.1080p.mkv", False, 9, "b" * 40, None, 2))
    item = await enable_strm(strm_db, commands, drive, runner, item, tmp_path / "review")
    run = await commands.run(operator(), item["subscription_id"], item["revision"], "pause-delivery")
    review = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert review["state"] == "waiting_review" and review["result"]["committed_artifacts"] == 2, review
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
    drive.add(CloudEntry("binding", "external", "root", "Show.S01E01.1080p.mkv", False, 8, "c" * 40, None, 3))
    await commands.jobs.resume(run.job_id, review["revision"], "recheck inventory")
    final = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert final["state"] == "succeeded" and len(list((tmp_path / "review").rglob("*.strm"))) == 3, final
    text = await notice(commands.db, run.job_id)
    assert "STRM 更新 3" in text and "新保存文件 1 个（5 B）" in text
    assert "S01E02" in text and "S01E01" not in text and "S01E03" not in text


@pytest.mark.asyncio
async def test_runtime_prepares_a_deliverable_early_failure(strm_db, monkeypatch):
    commands, drive, _, now, item = await setup_run(strm_db, {}, 1)
    run = await commands.run(operator(), item["subscription_id"], item["revision"], "catalog-failure")
    app = build_test_app(strm_db[2], enabled=True, drive_factory=lambda library: drive)
    runtime = app.state.media_workflows
    runtime.notification_settings = notification_settings

    async def offline(*args):
        raise MediaWorkflowError("UPSTREAM_ERROR", "private detail from provider")

    async with app.router.lifespan_context(app):
        monkeypatch.setattr(runtime.pipeline.metadata, "details", offline)
        final = await advance_job(runtime.runner, runtime.jobs, run.job_id, now=now)
        assert final["state"] == "failed" and final["error"]["code"] == "UPSTREAM_ERROR", final
        message = await notice(runtime.db, run.job_id)
        assert "订阅失败" in message and "UPSTREAM_ERROR" in message and "private" not in message


@pytest.mark.asyncio
async def test_shared_inventory_arriving_during_acquisition_stays_in_place(strm_db):
    commands, drive, runner, now, item = await setup_run(strm_db, {"candidate": ("Show.S01E01.1080p.mkv", (1,))}, 1, organize=True)
    await wire_organizer(commands, drive, runner)
    run = await commands.run(operator(), item["subscription_id"], item["revision"], "shared-inventory")
    child = await advance_job(runner, commands.jobs, run.job_id, now=now, child_kind="transfer.execute")
    external = CloudEntry("binding", "shared", "root", "Show.S01E01.1080p.mkv", False, 10, "e" * 40, None, 1)
    drive.add(external)
    async with commands.db.transaction() as tx:
        await record_inventory_file(tx, external, (EpisodeKey("tv", 99, 1, 1),), now[0])
    final = await advance_job(runner, commands.jobs, run.job_id, now=now)
    assert final["state"] == "succeeded" and final["result"]["counts"]["verified"] == 1, final
    assert (await commands.jobs.get(child["job_id"]))["result"]["outcome"] == "already_verified"
    assert final["result"]["outcome"] == "no_update"
    assert await drive.stat("binding", "shared") == external
    assert not await commands.db.fetchone("SELECT 1 FROM mw_outbox WHERE job_id=?", (run.job_id,))
