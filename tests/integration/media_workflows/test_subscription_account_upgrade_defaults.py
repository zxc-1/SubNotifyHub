"""Versioned subscription defaults and account-scoped replacement decisions."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from services.media_workflows.config import MediaConfig
from services.media_workflows.db import Db
from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_subscription_api import make_commands, operator
from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
from tests.integration.media_workflows.test_subscription_management_surface import _client, _save_config
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture
pytestmark = pytest.mark.asyncio


async def _enable_strm(commands, drive, runner, cleanup, tmp_path, item):
    from application.usecases.media_workflows.strm import StrmHandlers
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter

    db, jobs = commands.db, commands.jobs
    profiles = StrmStore(db)
    cleanup.grants = GrantService(db, commands.secrets)
    cleanup.writer = ArtifactWriter(db, jobs, (tmp_path,), cleanup.grants)
    profile = await profiles.create(
        StrmProfile(name="Show", binding_id="binding", cloud_root_id="root", output_root=str(tmp_path / "strm"), base_url="https://example.test")
    )
    generator = StrmGenerator(db, profiles, cleanup.writer, cleanup.grants, drive, analyses=AnalysisStore(db, jobs))
    StrmHandlers(generator, StrmCleanup(db, cleanup.writer, cleanup.grants, drive), PlanStore(db), OutboxStore(db)).register(runner._registry)
    return await commands.update(
        operator(), item["subscription_id"], item["revision"], {"strm_profile_id": profile["profile_id"], "policy": {"generate_strm": True}}, "enable-strm"
    )


async def test_subscription_defaults_expose_saved_cleanup_and_organization(strm_db):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        saved = await _save_config(
            client,
            {
                "subscription_defaults": {"cleanup": {"archive_cloud": True, "mode": "per_account", "accounts": {"binding": False}, "inactive_days": 30}},
                "organization": {"season_directory_format": "chinese_season", "year_strategy": "season_year"},
            },
            "display-defaults",
        )
        assert saved.status_code == 200, saved.text
        saved_values = saved.json()["data"]["values"]
        response = await client.get("/api/media/subscription-defaults")
        assert response.status_code == 200, response.text
        displayed = response.json()["data"]
        assert displayed.get("cleanup") == saved_values["subscription_defaults"]["cleanup"]
        assert displayed.get("organization") == saved_values["organization"]


@pytest.mark.parametrize(
    ("global_upgrade", "accounts", "replace_old"),
    [
        (False, {"binding": True, "other-binding": False}, True),
        (True, {"binding": False, "other-binding": True}, False),
        (False, {"other-binding": True}, False),
        (True, {"other-binding": False}, True),
    ],
)
async def test_account_upgrade_is_saved_frozen_and_used_for_acquisition_and_cleanup(strm_db, tmp_path, monkeypatch, global_upgrade, accounts, replace_old):
    sources = {"old": ("Show.S01E01.720p.mkv", (1,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    cleanup_service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    item = await _enable_strm(commands, drive, runner, cleanup_service, tmp_path, item)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "initial-delivery")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    old_path = Path((await commands.db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-old'"))[0])
    assert old_path.is_file()
    async with _client(commands) as client:
        saved = await _save_config(
            client,
            {"subscription_defaults": {"cleanup": {"upgrade_cloud": global_upgrade, "upgrade_strm": global_upgrade, "upgrade_accounts": accounts}}},
            "account-upgrades",
        )
        assert saved.status_code == 200, saved.text
        displayed = (await client.get("/api/media/subscription-defaults")).json()["data"]
        assert displayed["cleanup"]["upgrade_accounts"] == accounts
        reopened = await Db.open(strm_db[2])
        try:
            assert (await ConfigStore(reopened).get())["values"]["subscription_defaults"]["cleanup"]["upgrade_accounts"] == accounts
        finally:
            await reopened.close()

        # Unavailable upgrades must retain the old delivery without deleting it.
        unavailable = await commands.run(actor, item["subscription_id"], item["revision"], "unavailable")
        await _finish_subscription(runner, commands.jobs, unavailable.job_id, now)
        assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup'")
        assert len([call for call in drive.calls if call[0] == "receive"]) == 1

        sources["new"] = ("Show.S01E01.2160p.mkv", (1,))
        drive.sources["new"] = replace(drive.sources["old"], file_id="received-new", name=sources["new"][0], sha1="a" * 40)
        if not replace_old:
            # Even when filtering requires a new delivery, disabled upgrades preserve the old file.
            item = await commands.update(actor, item["subscription_id"], item["revision"], {"policy": {"quality": {"min_resolution": "1080p"}}}, "quality")
        accepted = await commands.run(actor, item["subscription_id"], item["revision"], "upgrade")
        job = await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (accepted.job_id,))
        assert bool(json.loads(job["input_json"])["subscription"].get("upgrade_baseline")) is replace_old
        changed = await _save_config(client, {"subscription_defaults": {"cleanup": {"upgrade_accounts": {"binding": not replace_old}}}}, "later-defaults")
        assert changed.status_code == 200, changed.text
        assert (await _finish_subscription(runner, commands.jobs, accepted.job_id, now))["state"] == "succeeded"

    cleanup = await commands.db.fetchone("SELECT input_json,job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (accepted.job_id,))
    assert bool(cleanup) is replace_old
    assert ("binding", "received-new") in drive.entries
    if replace_old:
        assert [(action["kind"], action["file_id"]) for action in json.loads(cleanup["input_json"])["manifest"]["actions"]] == [
            ("strm", "received-old"),
            ("cloud", "received-old"),
        ]

        async def delete(binding, file_id, key):
            del drive.entries[binding, file_id]

        monkeypatch.setattr(drive, "delete", delete, raising=False)
        assert (await _finish_subscription(runner, commands.jobs, cleanup["job_id"], now))["state"] == "succeeded"
    assert (("binding", "received-old") in drive.entries) is not replace_old
    assert old_path.exists() is not replace_old


async def test_account_upgrade_rejects_non_boolean_values_without_config_changes(strm_db):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        before = (await client.get("/api/media/config")).json()["data"]
        response = await _save_config(client, {"subscription_defaults": {"cleanup": {"upgrade_accounts": {"binding": "false"}}}}, "invalid-upgrade")
        assert response.status_code == 422, response.text
        assert (await client.get("/api/media/config")).json()["data"] == before


async def test_existing_json_keeps_independent_global_upgrade_switches():
    cleanup = MediaConfig.model_validate({"subscription_defaults": {"cleanup": {"upgrade_cloud": True, "upgrade_strm": False}}}).subscription_defaults.cleanup
    assert cleanup.upgrade_cloud_for("unconfigured-binding") is True
    assert cleanup.upgrade_strm_for("unconfigured-binding") is False


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("operation", ["archive", "expiry"])
async def test_account_archive_controls_cloud_and_strm_in_preview_and_execution(strm_db, tmp_path, monkeypatch, enabled, operation):
    from tests.integration.media_workflows.test_subscription_lifecycle import configure

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"old": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    item = await _enable_strm(commands, drive, runner, service, tmp_path, item)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "initial")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    path = Path((await commands.db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-old'"))[0])
    await configure(commands, mode="per_account", archive_cloud=not enabled, archive_strm=not enabled, accounts={"binding": enabled}, inactive_days=1)
    context = await commands._context(actor, None)
    _, preview = await service.preview(context, "preview", item["subscription_id"], item["revision"])
    assert bool(preview["actions"]) is enabled
    if enabled:
        assert [action["kind"] for action in preview["actions"]] == ["strm", "cloud"]
    _, overridden = await service.preview(context, "override", item["subscription_id"], item["revision"], cloud=False, strm=True)
    assert [action["kind"] for action in overridden["actions"]] == ["strm"]
    if operation == "archive":
        await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    else:
        assert await service.expire_inactive(now[0] + 2 * 86400_000) == 1
    cleanup = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup'")
    assert bool(cleanup) is enabled
    if enabled:

        async def delete(binding, file_id, key):
            del drive.entries[binding, file_id]

        monkeypatch.setattr(drive, "delete", delete, raising=False)
        assert (await _finish_subscription(runner, commands.jobs, cleanup["job_id"], now))["state"] == "succeeded"
    assert path.exists() is not enabled
    assert (("binding", "received-old") in drive.entries) is not enabled


@pytest.mark.parametrize("operation", ["archive", "expiry"])
async def test_changed_target_does_not_enable_cleanup_of_a_protected_previous_account(strm_db, tmp_path, monkeypatch, operation):
    from tests.integration.media_workflows.test_subscription_lifecycle import configure

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"old": ("Show.S01E01.720p.mkv", (1,))}, (-1, -1))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    item = await _enable_strm(commands, drive, runner, service, tmp_path, item)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "initial")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    path = Path((await commands.db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-old'"))[0])
    await commands.db.execute("INSERT INTO mw_bindings VALUES ('other','pan115','other-principal','other-credential',1,'verified',1,1)")
    item = await commands.update(
        actor,
        item["subscription_id"],
        item["revision"],
        {"target": {"binding_id": "other", "root_id": "0"}, "policy": {"generate_strm": False}, "strm_profile_id": None},
        "change-account",
    )
    await configure(commands, mode="per_account", accounts={"binding": False, "other": True}, inactive_days=1)
    context = await commands._context(actor, None)
    _, preview = await service.preview(context, "preview", item["subscription_id"], item["revision"])
    assert preview["actions"] == []
    _, overridden = await service.preview(context, "override", item["subscription_id"], item["revision"], cloud=False, strm=True)
    assert [(action["kind"], action["binding_id"]) for action in overridden["actions"]] == [("strm", "binding")]
    if operation == "archive":
        await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    else:
        assert await service.expire_inactive(now[0] + 2 * 86400_000) == 1
    assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup'")
    assert path.is_file() and ("binding", "received-old") in drive.entries


@pytest.mark.parametrize("field", ["accounts", "upgrade_accounts"])
async def test_account_policy_overrides_can_be_removed_to_follow_globals(strm_db, field):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        response = await _save_config(client, {"subscription_defaults": {"cleanup": {field: {"binding": True, "other": False}}}}, "initial")
        assert response.status_code == 200, response.text
        for key, mapping in (("remove-one", {"other": False}), ("clear-all", {})):
            response = await _save_config(client, {"subscription_defaults": {"cleanup": {field: mapping}}}, key)
            assert response.status_code == 200, response.text
            assert (await client.get("/api/media/subscription-defaults")).json()["data"]["cleanup"][field] == mapping
    config = MediaConfig.model_validate((await ConfigStore(commands.db).get())["values"])
    policy = config.subscription_defaults.cleanup
    assert policy.upgrade_cloud_for("binding") is False and policy.upgrade_strm_for("binding") is False
    assert policy.archive_for("binding") == (False, False)
