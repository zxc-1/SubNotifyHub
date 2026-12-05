"""Subscription file ownership, retention, replacement and cleanup recovery."""

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("modified", [False, True])
async def test_archive_strm_created_after_delivery_preserves_cloud_and_external_edits(strm_db, tmp_path, monkeypatch, modified):
    from pathlib import Path

    from application.usecases.media_workflows.strm import StrmHandlers
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    db, secrets, _ = strm_db
    roots = StrmStore(db)
    service.grants = GrantService(db, secrets)
    service.writer = ArtifactWriter(db, commands.jobs, (tmp_path,), service.grants)
    profile = await roots.create(
        StrmProfile(name="Show", binding_id="binding", cloud_root_id="root", output_root=str(tmp_path / "strm"), base_url="https://example.test")
    )
    generator = StrmGenerator(db, roots, service.writer, service.grants, drive, analyses=AnalysisStore(db, commands.jobs))
    StrmHandlers(generator, StrmCleanup(db, service.writer, service.grants, drive), PlanStore(db), OutboxStore(db)).register(runner._registry)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    item = await commands.update(
        actor, item["subscription_id"], item["revision"], {"strm_profile_id": profile["profile_id"], "policy": {"generate_strm": True}}, "enable-strm"
    )
    second = await commands.run(actor, item["subscription_id"], item["revision"], "second")
    done = await _finish_subscription(runner, commands.jobs, second.job_id, now)
    assert done["state"] == "succeeded" and done["result"]["committed_artifacts"] == 1, done
    path = Path((await db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-e01'"))[0])
    assert path.is_file()
    if modified:
        path.write_text("external edit")
    await configure(commands, archive_strm=True)
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    job = await db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND subject_ref=?", (item["subscription_id"],))
    assert job is not None
    result = await _finish_subscription(runner, commands.jobs, job[0], now)
    assert result["state"] == ("failed" if modified else "succeeded"), result
    assert path.exists() is modified
    assert ("binding", "received-e01") in drive.entries


def install_cleanup(commands, drive, runner, monkeypatch):
    from application.usecases.media_workflows.directory_actions import DirectoryActions
    from application.usecases.media_workflows.subscription_lifecycle import KIND, SubscriptionLifecycle
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.receipts import ReceiptStore

    directory = DirectoryActions(LibraryStore(commands.db, commands.jobs), commands.jobs, ReceiptStore(commands.db, commands.jobs), commands.requests, drive)
    service = SubscriptionLifecycle(commands, directory, None, None)
    runner._registry.register(KIND, service.handle, control=service.control)

    async def verify(binding):
        return (await directory.library.binding(binding)).principal_digest

    monkeypatch.setattr(drive, "verify_binding", verify)
    return service


@pytest.mark.asyncio
async def test_archive_cleanup_reconciles_a_lost_delete_reply_without_resending(strm_db, monkeypatch):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    await configure(commands, archive_cloud=True)
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    job = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND subject_ref=?", (item["subscription_id"],))
    deleted = []
    original_stat = drive.stat
    unavailable = False

    async def delete(binding, file_id, key):
        nonlocal unavailable
        deleted.append((binding, file_id))
        del drive.entries[binding, file_id]
        unavailable = True
        raise OSError("reply lost")

    async def stat(binding, file_id):
        if unavailable:
            raise MediaWorkflowError("UPSTREAM_ERROR", "read unavailable")
        return await original_stat(binding, file_id)

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    monkeypatch.setattr(drive, "stat", stat)
    assert await runner.run_once()
    pending = await commands.jobs.get(job[0])
    assert pending["state"] == "reconciling", pending
    assert deleted == [("binding", "received-e01")]
    unavailable = False
    now[0] += 60_000
    done = await _finish_subscription(runner, commands.jobs, job[0], now)
    assert done["state"] == "succeeded", done
    assert done["result"]["deleted"] == 1 and deleted == [("binding", "received-e01")]
    assert (await service.directory.receipts.get(f"{job[0]}:remove:0"))["state"] == "confirmed"


async def configure(commands, **settings):
    from services.media_workflows.stores.config import ConfigStore

    store = ConfigStore(commands.db)
    async with commands.db.transaction() as tx:
        revision = (await store.get(tx=tx))["revision"]
        return await store.update_in(tx, revision, {"subscription_defaults": {"cleanup": settings}}, "admin:test")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("global_cloud", "mapping", "expected"),
    [
        (True, {"binding": False, "second-binding": True}, False),
        (False, {"binding": True, "second-binding": False}, True),
        (True, {"second-binding": False}, True),
    ],
)
async def test_archive_cloud_uses_account_policy_in_preview_and_expiry(strm_db, monkeypatch, global_cloud, mapping, expected):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    await commands.db.execute("""INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,verified_at_ms,created_at_ms)
                                 VALUES('second-binding','pan115','second-principal','test:second','verified',1,1)""")
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    await configure(commands, archive_cloud=global_cloud, mode="per_account", accounts=mapping, inactive_days=1)
    ctx = await commands._context(actor, None)
    _, preview = await service.preview(ctx, "preview", item["subscription_id"], item["revision"])
    assert bool(preview["actions"]) is expected
    _, override = await service.preview(ctx, "override", item["subscription_id"], item["revision"], cloud=not expected)
    assert bool(override["actions"]) is not expected
    assert await service.expire_inactive(now[0] + 2 * 86400_000) == 1
    assert bool(await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup'")) is expected


@pytest.mark.asyncio
async def test_new_subscription_does_not_claim_a_file_with_an_unresolved_cleanup(strm_db, monkeypatch):
    from tests.integration.media_workflows.test_subscription_api import tv

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    related = (
        await commands.create(
            actor,
            {
                **tv(),
                "variant": "other",
                "lifecycle": "paused",
                "policy": {"search_sources": ["manual"]},
                "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}},
            },
            "other",
        )
    )["subscription"]
    await commands.add_source(actor, related["subscription_id"], 1, "https://115.com/s/synthetic", None, "other-source")
    related = await commands.resume(actor, related["subscription_id"], 2, "other-resume")
    await configure(commands, archive_cloud=True)
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")

    async def delayed_delete(*args):
        raise OSError("remote completion pending")

    monkeypatch.setattr(drive, "delete", delayed_delete, raising=False)
    assert await runner.run_once()
    assert (await commands.db.fetchone("SELECT state FROM mw_jobs WHERE kind='subscription.cleanup'"))[0] == "reconciling"
    second = await commands.run(actor, related["subscription_id"], related["revision"], "second")
    for _ in range(100):
        if not await runner.run_once():
            now[0] += 1000
        state = (await commands.jobs.get(second.job_id))["state"]
        if state in {"waiting_retry", "failed", "succeeded"}:
            break
    assert state == "waiting_retry"
    assert not await commands.db.fetchone(
        "SELECT 1 FROM mw_subscription_items WHERE subscription_id=? AND file_id='received-e01'", (related["subscription_id"],)
    )


@pytest.mark.asyncio
async def test_cleanup_preserves_a_file_when_its_parent_tree_left_the_subscription_root(strm_db, monkeypatch):
    from dataclasses import replace

    from domain.media_workflows.library import CloudEntry

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    folder = CloudEntry("binding", "nested", "root", "Nested", True, 0, None, None, None)
    drive.add(folder)
    drive.add(replace(await drive.stat("binding", "received-e01"), parent_id="nested"))
    await commands.db.execute("UPDATE mw_subscription_deliveries SET identity_json=json_set(identity_json,'$.parent_id','nested') WHERE file_id='received-e01'")
    await configure(commands, archive_cloud=True)
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    job = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND subject_ref=?", (item["subscription_id"],))
    drive.add(replace(folder, parent_id="0"))

    async def delete(binding, file_id, key):
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    done = await _finish_subscription(runner, commands.jobs, job[0], now)
    assert done["state"] == "failed" and ("binding", "received-e01") in drive.entries


@pytest.mark.asyncio
async def test_expiry_skips_unknown_watermark_and_archives_stale_unscheduled_subscriptions(strm_db):
    from application.usecases.media_workflows.subscription_lifecycle import SubscriptionLifecycle
    from tests.integration.media_workflows.test_subscription_api import tv

    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    untouched = (await commands.create(actor, {**tv(), "variant": "unknown-last-save", "lifecycle": "paused"}, "other"))["subscription"]
    await commands.db.execute("UPDATE mw_subscriptions SET created_origin='import' WHERE subscription_id=?", (untouched["subscription_id"],))
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    await configure(commands, inactive_days=2)
    lifecycle = SubscriptionLifecycle(commands, None, None, None)
    assert not item["schedule"]["enabled"]
    assert await lifecycle.expire_inactive(now[0]) == 0
    now[0] += 3 * 86400_000
    await commands.db.execute("UPDATE mw_runtime_control SET scheduler_paused=1")
    assert await lifecycle.expire_inactive(now[0]) == 0
    assert (await commands.get(actor, item["subscription_id"]))["lifecycle"] == "active"
    await commands.db.execute("UPDATE mw_runtime_control SET scheduler_paused=0")
    assert await lifecycle.expire_inactive(now[0]) == 1
    assert (await commands.get(actor, item["subscription_id"]))["lifecycle"] == "archived"
    assert (await commands.get(actor, untouched["subscription_id"]))["lifecycle"] == "paused"
    assert await lifecycle.expire_inactive(now[0]) == 0


@pytest.mark.asyncio
async def test_configured_archive_freezes_only_its_managed_files(strm_db):
    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    await configure(commands, archive_cloud=True)
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    row = await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE kind='subscription.cleanup' AND subject_ref=?", (item["subscription_id"],))
    assert row is not None
    import json

    assert [action["file_id"] for action in json.loads(row[0])["manifest"]["actions"]] == ["received-e01"]


@pytest.mark.asyncio
@pytest.mark.parametrize("raise_minimum", [False, True])
async def test_upgrade_only_cleans_old_version_after_new_delivery(strm_db, raise_minimum, monkeypatch):
    from dataclasses import replace

    sources = {"old": ("Show.S01E01.720p.mkv", (1,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "low")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    assert ("binding", "received-old") in drive.entries
    await configure(commands, upgrade_cloud=True)
    if raise_minimum:
        item = await commands.update(actor, item["subscription_id"], item["revision"], {"policy": {"quality": {"min_resolution": "1080p"}}}, "quality")
    unavailable = await commands.run(actor, item["subscription_id"], item["revision"], "upgrade-unavailable")
    await _finish_subscription(runner, commands.jobs, unavailable.job_id, now)
    assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup'")
    assert len([call for call in drive.calls if call[0] == "receive"]) == 1
    sources["new"] = ("Show.S01E01.2160p.mkv", (1,))
    drive.sources["new"] = replace(drive.sources["old"], file_id="received-new", name=sources["new"][0], sha1="a" * 40)
    new = await commands.run(actor, item["subscription_id"], item["revision"], "upgrade")
    assert (await _finish_subscription(runner, commands.jobs, new.job_id, now))["state"] == "succeeded"
    row = await commands.db.fetchone("SELECT input_json,job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (new.job_id,))
    assert row is not None
    import json

    assert [action["file_id"] for action in json.loads(row[0])["manifest"]["actions"]] == ["received-old"]

    async def delete(binding, file_id, key):
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    if not raise_minimum:
        del drive.entries["binding", "received-new"]
    cleanup = await _finish_subscription(runner, commands.jobs, row[1], now)
    if raise_minimum:
        assert cleanup["state"] == "succeeded" and ("binding", "received-old") not in drive.entries
    else:
        assert cleanup["state"] == "failed" and ("binding", "received-old") in drive.entries


@pytest.mark.asyncio
async def test_archive_cleanup_previews_only_delivered_targets_and_rechecks_sharing(strm_db):
    from application.usecases.media_workflows.directory_actions import DirectoryActions
    from application.usecases.media_workflows.subscription_lifecycle import SubscriptionLifecycle
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.receipts import ReceiptStore

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    actions = DirectoryActions(LibraryStore(commands.db, commands.jobs), commands.jobs, ReceiptStore(commands.db, commands.jobs), commands.requests, drive)
    lifecycle = SubscriptionLifecycle(commands, actions, None, None)
    runner._registry.register("subscription.cleanup", lifecycle.handle, control=lifecycle.control)
    actor = operator()
    selection = {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}}
    item = await _activate_manual_subscription(commands, actor, selection, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    archived = await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    context = await commands._context(actor, None)
    status, preview = await lifecycle.preview(context, "preview", archived["subscription_id"], archived["revision"], cloud=True, strm=False)
    assert status == 200
    assert [action["before"]["file_id"] for action in preview["actions"]] == ["received-e01"]
    from tests.integration.media_workflows.test_subscription_api import tv

    shared = (await commands.create(actor, {**tv(), "variant": "shared", "lifecycle": "paused"}, "create-shared"))["subscription"]
    await commands.db.execute(
        """INSERT INTO mw_subscription_items(subscription_id,season,episode,acquisition_state,artifact_state,binding_id,file_id)
           VALUES(?,1,1,'verified','not_requested','binding','received-e01')""",
        (shared["subscription_id"],),
    )
    _, accepted = await lifecycle.confirm(context, "confirm", archived["subscription_id"], preview["preview_id"], preview["digest"])
    result = await _finish_subscription(runner, commands.jobs, accepted["job_id"], now)
    assert result["state"] == "succeeded", result
    assert result["result"]["shared"] == 1 and result["result"]["deleted"] == 0
    assert ("binding", "received-e01") in drive.entries


@pytest.mark.asyncio
async def test_episode_refetch_freezes_its_scope_without_replacing_other_progress(strm_db):
    from application.usecases.media_workflows.subscription_lifecycle import SubscriptionLifecycle

    commands, _, runner, now = await _wire_manual_subscription(
        strm_db,
        {"e01": ("Show.S01E01.2160p.mkv", (1,)), "e02": ("Show.S01E02.2160p.mkv", (2,))},
        (-1, -1),
    )
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    service = SubscriptionLifecycle(commands, None, None, None)
    context = await commands._context(actor, None)
    _, accepted = await service.refetch(context, "refetch", item["subscription_id"], item["revision"], season=1, episode=2)
    row = await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (accepted["job_id"],))
    import json

    frozen = json.loads(row[0])
    assert frozen["subscription"]["selection"]["episode_ranges"]["1"]["min_episode"] == 2
    assert frozen["subscription"]["selection"]["episode_ranges"]["1"]["max_episode"] == 2
    assert "received-e02" in frozen["refetch"]["excluded_file_ids"]
    await _finish_subscription(runner, commands.jobs, accepted["job_id"], now)
    current = await commands.get(actor, item["subscription_id"])
    assert current["selection"] == item["selection"]
    progress = await commands.db.fetchall(
        "SELECT episode,file_id FROM mw_subscription_items WHERE subscription_id=? ORDER BY episode", (item["subscription_id"],)
    )
    assert (1, "received-e01") in [tuple(row) for row in progress]


@pytest.mark.asyncio
async def test_real_delivery_records_ownership_and_no_update_preserves_its_watermark(strm_db):
    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}}, {})
    before = await commands.get(actor, item["subscription_id"])
    assert "last_saved_at" in before and before["last_saved_at"] is None
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    saved = await commands.get(actor, item["subscription_id"])
    assert saved["last_saved_at"] is not None
    owned = await commands.db.fetchall(
        "SELECT season,episode,binding_id,file_id FROM mw_subscription_deliveries WHERE subscription_id=?", (item["subscription_id"],)
    )
    assert [tuple(row) for row in owned] == [(1, 1, "binding", "received-e01")]
    now[0] += 24 * 3600 * 1000
    second = await commands.run(actor, item["subscription_id"], saved["revision"], "second")
    assert (await _finish_subscription(runner, commands.jobs, second.job_id, now))["state"] == "succeeded"
    assert (await commands.get(actor, item["subscription_id"]))["last_saved_at"] == saved["last_saved_at"]
