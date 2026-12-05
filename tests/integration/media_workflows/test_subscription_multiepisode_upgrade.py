from dataclasses import replace

import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_tmdb_organization import Catalog, subscription_app
from tests.integration.media_workflows.test_subscription_upgrade_safety import UpgradeDrive
from tests.media_workflows_support import advance_job


class TwoEpisodes(Catalog):
    async def fetch_detail(self, *args, **kwargs):
        details = await super().fetch_detail(*args, **kwargs)
        details["seasons"][0]["episode_count"] = 2
        return details

    async def get_json(self, path):
        season = await super().get_json(path)
        season["episodes"].append({"episode_number": 2, "air_date": "2024-01-01"})
        return season


class MultiEpisodeDrive(UpgradeDrive):
    def digest(self, version):
        return f"{version:040x}"

    async def expand(self, *args, **kwargs):
        result = await super().expand(*args, **kwargs)
        return replace(result, candidates=(replace(result.candidates[0], expected_sha1=self.digest(self.receives + 1)),))

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        self.receives += 1
        file_id = "received" if self.receives == 1 else f"received-{self.receives}"
        self.add(CloudEntry(binding_id, file_id, parent_id, self.filename, False, 100, self.digest(self.receives), None, 1))


async def create_subscription(runtime, binding, *, upgrade_enabled, organize):
    runtime.catalog._gateway = TwoEpisodes()
    async with runtime.db.transaction() as tx:
        await runtime.config.update_in(
            tx,
            1,
            {
                "search": {"sources": [{"id": "manual", "enabled": True}]},
                "subscription_defaults": {"target": {"binding_id": binding, "root_id": "0"}, "cleanup": {"upgrade_cloud": upgrade_enabled}},
            },
            "test",
        )
    actor = operator()
    commands = runtime.subscription_commands
    item = (
        await commands.create(
            actor,
            {
                "media_type": "tv",
                "tmdb_id": 42,
                "title": "Feature",
                "lifecycle": "paused",
                "selection": {"mode": "explicit", "seasons": [1]},
                "policy": {"organize": organize},
            },
            "create",
        )
    )["subscription"]
    sid = item["subscription_id"]
    await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
    return sid


async def run_subscription(runtime, sid, key):
    actor = operator()
    commands = runtime.subscription_commands
    item = await commands.get(actor, sid)
    if item["lifecycle"] == "paused":
        item = await commands.resume(actor, sid, item["revision"], f"{key}-resume")
    accepted = await commands.run(actor, sid, item["revision"], key)
    result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
    assert result["state"] == "succeeded", (result["error"], result["result"])
    rows = await runtime.db.fetchall(
        "SELECT episode,file_id FROM mw_subscription_items WHERE subscription_id=? ORDER BY episode",
        (sid,),
    )
    return accepted.job_id, [tuple(row) for row in rows]


@pytest.mark.asyncio
@pytest.mark.parametrize("upgrade_enabled", [False, True])
@pytest.mark.parametrize("organize", [False, True])
async def test_lower_quality_pack_fills_missing_episode_without_downgrading_existing(tmp_path, upgrade_enabled, organize):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = MultiEpisodeDrive("tv")
    drive.filename = "Feature.S01E01-E02.1080p.mkv"
    async with subscription_app(path, drive) as (runtime, _):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "old", "0", "Feature.S01E01.2160p.mkv", False, 90, "b" * 40, None, 1))
        sid = await create_subscription(runtime, binding, upgrade_enabled=upgrade_enabled, organize=organize)
        _, items = await run_subscription(runtime, sid, "run")

        assert items == [(1, "old"), (2, "received")]
        assert drive.receives == 1
        assert drive.entries[binding, "received"].name == ("Feature.S01E01-E02.mkv" if organize else drive.filename)
        assert not [call for call in drive.calls if call[0] == "delete"]


@pytest.mark.asyncio
@pytest.mark.parametrize("had_better_first_episode", [False, True])
async def test_quality_upgrade_keeps_owned_pack_that_still_covers_another_episode(tmp_path, had_better_first_episode):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = MultiEpisodeDrive("tv")
    drive.filename = "Feature.S01E01-E02.1080p.mkv"
    async with subscription_app(path, drive) as (runtime, _):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        if had_better_first_episode:
            drive.add(CloudEntry(binding, "old", "0", "Feature.S01E01.2160p.mkv", False, 90, "b" * 40, None, 1))
        sid = await create_subscription(runtime, binding, upgrade_enabled=True, organize=True)
        _, initial = await run_subscription(runtime, sid, "initial")
        assert initial == [(1, "old" if had_better_first_episode else "received"), (2, "received")]

        if had_better_first_episode:
            del drive.entries[binding, "old"]
        upgrade_episode = 2 if had_better_first_episode else 1
        drive.filename = f"Feature.S01E{upgrade_episode:02}.2160p.mkv"
        job_id, upgraded = await run_subscription(runtime, sid, "upgrade")

        assert upgraded == [(ep, "received-2" if ep == upgrade_episode else "received") for ep in (1, 2)]
        assert not await runtime.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (job_id,))
        assert drive.receives == 2
        assert (binding, "received") in drive.entries
