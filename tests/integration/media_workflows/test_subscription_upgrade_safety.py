import hashlib
import json

import httpx
import pytest

from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.normalizer import build_media_evidence
from tests.integration.media_workflows.test_subscription_api import operator
from tests.integration.media_workflows.test_subscription_tmdb_organization import Catalog, ReceivingDrive, drive_path, save_directory, subscription_app
from tests.media_workflows_support import advance_job


class UpgradeDrive(ReceivingDrive):
    async def delete(self, binding_id, file_id, key):
        self.calls.append(("delete", file_id))
        del self.entries[binding_id, file_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("upgrade_enabled", [False, True])
async def test_subscription_organization_never_deletes_unowned_old_version(tmp_path, upgrade_enabled):
    path = tmp_path / "upgrade.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = UpgradeDrive("movie")
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        parent = "0"
        for identifier, name in (("library", "Library"), ("category", "国产"), ("selection", "精选"), ("title", "Feature (2024)")):
            drive.add(CloudEntry(binding, identifier, parent, name, True, 0, None, None, 1))
            parent = identifier
        drive.add(CloudEntry(binding, "old", "title", "Feature.2024.720p.mkv", False, 90, "b" * 40, None, 1))
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(
                tx,
                1,
                {
                    "search": {"sources": [{"id": "manual", "enabled": True}]},
                    "subscription_defaults": {
                        "target": {"binding_id": binding, "root_id": "library"},
                        "cleanup": {"upgrade_cloud": upgrade_enabled, "upgrade_strm": False},
                    },
                },
                "test",
            )
        await save_directory(client, "movie")
        commands = runtime.subscription_commands
        item = (
            await commands.create(
                actor,
                {
                    "media_type": "movie",
                    "tmdb_id": 42,
                    "title": "Feature",
                    "lifecycle": "paused",
                    "policy": {"quality": {"min_resolution": None if upgrade_enabled else "1080p"}},
                },
                "create",
            )
        )["subscription"]
        sid = item["subscription_id"]
        added = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, added["revision"], "activate")
        accepted = await commands.run(actor, sid, active["revision"], "run")
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
        assert result["state"] == "succeeded", result
        assert (binding, "old") in drive.entries
        assert not [call for call in drive.calls if call[0] == "delete"]
        assert drive.receives == 1
        assert drive_path(drive, binding, "received") == "Library/国产/精选/Feature (2024)/Feature.2024.mkv"


@pytest.mark.asyncio
@pytest.mark.parametrize("irrelevant", ["future_episode", "lower_quality"])
async def test_validation_quota_counts_only_currently_deliverable_resources(tmp_path, monkeypatch, irrelevant):
    class DemandCatalog(Catalog):
        async def fetch_detail(self, *args, **kwargs):
            details = await super().fetch_detail(*args, **kwargs)
            details["seasons"][0]["episode_count"] = 2
            return details

        async def get_json(self, path):
            return {
                "season_number": 1,
                "air_date": "2024-01-01",
                "episodes": [{"episode_number": 1, "air_date": "2024-01-01"}, {"episode_number": 2, "air_date": "2100-01-01"}],
            }

    class DemandDrive(UpgradeDrive):
        async def expand(self, hit, deadline, max_candidates, *, query):
            episode = hit.evidence.episodes[0].episode
            name = f"Feature.S01E{episode:02}.{hit.evidence.quality['resolution']}.mkv"
            self.calls.append(("expand", name))
            return ExpandedShare(
                (
                    SourceCandidate(
                        name,
                        "pan115",
                        {"file_id": name, "name": name},
                        hit.secret_ref,
                        build_media_evidence(name, query, None, None),
                        100,
                        hashlib.sha1(name.encode()).hexdigest(),
                        hit.provenance,
                    ),
                ),
                True,
                None,
                None,
            )

        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.receives += 1
            self.add(CloudEntry(binding_id, "received", parent_id, source_file_id, False, 100, hashlib.sha1(source_file_id.encode()).hexdigest(), None, 1))

    first = "Feature.S01E02.2160p.mkv" if irrelevant == "future_episode" else "Feature.S01E01.720p.mkv"

    async def pansou_get(url, params, timeout):
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "total": 2,
                    "merged_by_type": {
                        "115": [
                            {"url": "https://115.com/s/first", "note": first},
                            {"url": "https://115.com/s/second", "note": "Feature.S01E01.2160p.mkv"},
                        ]
                    },
                },
            },
        )

    monkeypatch.setattr(PansouSource, "_get", staticmethod(pansou_get))
    path = tmp_path / "quota.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = DemandDrive("tv")
    actor = operator()
    async with subscription_app(path, drive) as (runtime, _):
        runtime.catalog._gateway = DemandCatalog()
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        if irrelevant == "lower_quality":
            drive.add(CloudEntry(binding, "old", "0", "Feature.S01E01.1080p.mkv", False, 90, "b" * 40, None, 1))
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(
                tx,
                1,
                {
                    "search": {
                        "sources": [{"id": "pansou", "enabled": True}],
                        "pansou": {"base_url": "https://search.example.test"},
                        "max_keywords": 1,
                        "validation": {"max_valid_discovered": 1, "max_attempted": 2, "interval_seconds": 0},
                    },
                    "subscription_defaults": {"target": {"binding_id": binding, "root_id": "0"}, "cleanup": {"upgrade_cloud": irrelevant == "lower_quality"}},
                },
                "test",
            )
        commands = runtime.subscription_commands
        item = (
            await commands.create(
                actor,
                {"media_type": "tv", "tmdb_id": 42, "title": "Feature", "selection": {"mode": "explicit", "seasons": [1]}, "policy": {"organize": False}},
                "create",
            )
        )["subscription"]
        accepted = await commands.run(actor, item["subscription_id"], item["revision"], "run")
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
        assert result["state"] == "succeeded", (result["error"], result["result"])
        assert drive.receives == 1
        assert drive.entries[binding, "received"].name == "Feature.S01E01.2160p.mkv"
        assert len([call for call in drive.calls if call[0] == "expand"]) == 2
        candidates = result["result"]["search"]["candidates"]
        first_decision = next(row for row in candidates if row["candidate_id"] == first)
        assert first_decision["decision"] == "rejected"
        assert first_decision["reason_code"] == ("EPISODE_NOT_CURRENTLY_REQUIRED" if irrelevant == "future_episode" else "QUALITY_NOT_BETTER")


@pytest.mark.asyncio
async def test_organized_delivery_keeps_quality_and_rejects_downgrade(tmp_path):
    path = tmp_path / "quality.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = UpgradeDrive("movie")
    drive.filename = "Feature.2024.2160p.mkv"
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(
                tx,
                1,
                {
                    "search": {"sources": [{"id": "manual", "enabled": True}]},
                    "subscription_defaults": {"target": {"binding_id": binding, "root_id": "0"}, "cleanup": {"upgrade_cloud": True}},
                },
                "test",
            )
        await save_directory(client, "movie")
        commands = runtime.subscription_commands
        item = (await commands.create(actor, {"media_type": "movie", "tmdb_id": 42, "title": "Feature", "lifecycle": "paused"}, "create"))["subscription"]
        sid = item["subscription_id"]
        added = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, added["revision"], "activate")
        accepted = await commands.run(actor, sid, active["revision"], "first")
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
        assert result["state"] == "succeeded", result
        row = await runtime.db.fetchone("SELECT identity_json FROM mw_subscription_deliveries WHERE subscription_id=?", (sid,))
        identity = json.loads(row[0])
        assert identity.get("quality", {}).get("resolution") == "2160p"
        drive.filename = "Feature.2024.1080p.mkv"
        item = await commands.get(actor, sid)
        active = await commands.resume(actor, sid, item["revision"], "resume")
        accepted = await commands.run(actor, sid, active["revision"], "second")
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
        assert result["state"] == "succeeded", result
        assert drive.receives == 1
        assert not [call for call in drive.calls if call[0] == "delete"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,absolute,retry_strm", [(mode, absolute, False) for mode in (None, "raw", "organized") for absolute in (False, True)] + [("raw", False, True)]
)
async def test_upgrade_restores_formal_name_only_after_verified_delivery_and_cleanup(tmp_path, monkeypatch, mode, absolute, retry_strm):
    from dataclasses import replace

    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.subscriptions.inventory import InventoryStore

    class VersionDrive(UpgradeDrive):
        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.receives += 1
            self.add(CloudEntry(binding_id, str(self.receives), parent_id, self.filename, False, 100, str(self.receives) * 40, None, 1))

        async def expand(self, *args, **kwargs):
            result = await super().expand(*args, **kwargs)
            return replace(result, candidates=(replace(result.candidates[0], expected_sha1=str(self.receives + 1) * 40),))

    path = tmp_path / "restore.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = VersionDrive("movie")
    actor = operator()
    async with subscription_app(path, drive, allowed_roots=[tmp_path]) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, 1))
        profile = (
            await StrmStore(runtime.db).create(
                StrmProfile(
                    binding_id=binding, cloud_root_id="0", output_root=str(tmp_path / "strm"), base_url="https://example.test", name="Library", mode=mode
                )
            )
            if mode
            else None
        )
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(
                tx,
                1,
                {"subscription_defaults": {"target": {"binding_id": binding, "root_id": "library"}, "cleanup": {"upgrade_cloud": True, "upgrade_strm": True}}},
                "test",
            )
        await save_directory(client, "movie", "/Movies" if absolute else "国产/精选")
        commands = runtime.subscription_commands
        item = (
            await commands.create(
                actor,
                {
                    "media_type": "movie",
                    "tmdb_id": 42,
                    "title": "Feature",
                    "lifecycle": "paused",
                    "strm_profile_id": profile["profile_id"] if profile else None,
                    "policy": {"generate_strm": bool(mode)},
                },
                "create",
            )
        )["subscription"]
        sid = item["subscription_id"]
        source = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, source["revision"], "activate")
        accepted = await commands.run(actor, sid, active["revision"], "initial")
        now = [runtime.jobs.clock()]
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id, now=now)
        assert result["state"] == "succeeded", (result["error"], result["result"])
        old_path = drive_path(drive, binding, "1")
        old_strm = list((tmp_path / "strm").rglob("*.strm"))
        drive.filename = "Feature.2024.2160p.mkv"
        item = await commands.get(actor, sid)
        active = await commands.resume(actor, sid, item["revision"], "resume")
        accepted = await commands.run(actor, sid, active["revision"], "upgrade")
        if retry_strm:
            for _ in range(100):
                child = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='strm.generate' AND parent_job_id=?", (accepted.job_id,))
                if child:
                    break
                if not await runtime.runner.run_once():
                    now[0] += 5000
            assert child
            current = await runtime.jobs.get(child[0])
            await runtime.jobs.cancel(child[0], current["revision"])
            partial = await advance_job(runtime.runner, runtime.jobs, accepted.job_id, now=now)
            assert partial["state"] == "partial_success", (partial["result"], await runtime.jobs.get(child[0]))
            assert (binding, "1") in drive.entries and all(file.exists() for file in old_strm)
            assert not await runtime.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (accepted.job_id,))
            await runtime.jobs.retry(accepted.job_id, partial["revision"])
        result = await advance_job(runtime.runner, runtime.jobs, accepted.job_id, now=now)
        assert result["state"] == "succeeded", (result["error"], result["result"])
        assert drive.receives == 2
        assert drive_path(drive, binding, "1") == old_path
        assert all(file.exists() for file in old_strm)
        cleanup = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind='subscription.cleanup'", (accepted.job_id,))
        assert cleanup

        async def verified(binding_id):
            return (await runtime.library.binding(binding_id)).principal_digest

        monkeypatch.setattr(drive, "verify_binding", verified)
        result = await advance_job(runtime.runner, runtime.jobs, cleanup[0], now=now)
        assert result["state"] == "succeeded", (result["error"], result["result"])
        assert (binding, "1") not in drive.entries
        assert drive_path(drive, binding, "2") == old_path
        observed = await InventoryStore(runtime.db).inspect(await commands.get(actor, sid), drive=drive)
        assert {file["file_id"] for file in observed.satisfying.values()} == {"2"}
        if mode:
            assert list((tmp_path / "strm").rglob("*.strm")) == old_strm
