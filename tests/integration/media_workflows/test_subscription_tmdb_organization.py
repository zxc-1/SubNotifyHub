import json
from contextlib import asynccontextmanager

import httpx
import pytest

from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.normalizer import build_media_evidence
from tests.integration.media_workflows.test_subscription_api import operator
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app


class Catalog:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        return {
            "id": tmdb_id,
            "title": "Feature",
            "name": "Feature",
            "release_date": "2024-01-01",
            "first_air_date": "2024-01-01",
            "genres": [{"id": 18}],
            "original_language": "zh",
            "production_countries": [{"iso_3166_1": "CN"}],
            "origin_country": ["CN"],
            "seasons": [{"season_number": 1, "episode_count": 1, "air_date": "2024-01-01"}],
        }

    async def get_json(self, path):
        return {"season_number": 1, "air_date": "2024-01-01", "episodes": [{"episode_number": 1, "air_date": "2024-01-01"}]}


class ReceivingDrive(FakeDrive):
    def __init__(self, media_type):
        super().__init__()
        self.filename = "Feature.2024.1080p.mkv" if media_type == "movie" else "Feature.S01E01.2024.1080p.mkv"
        self.receives = 0

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        self.receives += 1
        self.add(CloudEntry(binding_id, "received", parent_id, self.filename, False, 100, "a" * 40, None, 1))

    async def expand(self, hit, deadline, max_candidates, *, query):
        return ExpandedShare(
            (
                SourceCandidate(
                    "source",
                    "pan115",
                    {"file_id": "source", "name": self.filename},
                    hit.secret_ref,
                    build_media_evidence(self.filename, query, None, None),
                    100,
                    "a" * 40,
                    hit.provenance,
                ),
            ),
            True,
            None,
            None,
        )


@asynccontextmanager
async def subscription_app(path, drive, *, allowed_roots=()):
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=allowed_roots)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        runtime.catalog._gateway = Catalog()
        runtime.search.expand_share = drive.expand
        yield runtime, client


async def save_directory(client, media_type, path="国产/精选"):
    config = (await client.get("/api/media/config")).json()["data"]
    response = await client.post(
        "/api/media/organization/import",
        headers={"Idempotency-Key": f"directory-{config['revision']}"},
        json={
            "expected_revision": config["revision"],
            "document": {
                "version": "1.0",
                "tmdbDirectoryConfig": {
                    "中文精选": {
                        "media_types": [media_type],
                        "path": path,
                        "priority": 1,
                        "title_style": "with_year",
                        "rename_templates": {"movie": "movie_simple", "tv": "tv_simple"},
                        "conditions": {"genre_ids": "18", "original_language": "zh", "origin_country": "CN", "release_year": "2024"},
                    }
                },
            },
        },
    )
    assert response.status_code == 200, response.text


def drive_path(drive, binding, file_id):
    parts = []
    while file_id != "0":
        entry = drive.entries[binding, file_id]
        parts.append(entry.name)
        file_id = entry.parent_id
    return "/".join(reversed(parts))


@pytest.mark.asyncio
@pytest.mark.parametrize("media_type", ["movie", "tv"])
@pytest.mark.parametrize("save_after_create", [False, True])
async def test_default_subscription_uses_tmdb_directory_and_frozen_rules_after_reopen(tmp_path, media_type, save_after_create):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = ReceivingDrive(media_type)
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, 1))
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(
                tx,
                1,
                {
                    "search": {"sources": [{"id": "manual", "enabled": True}]},
                    "subscription_defaults": {"target": {"binding_id": binding, "root_id": "library"}},
                },
                "test",
            )
        if not save_after_create:
            await save_directory(client, media_type)
        commands = runtime.subscription_commands
        created = await commands.create(actor, {"media_type": media_type, "tmdb_id": 42, "title": "Feature", "lifecycle": "paused"}, "create")
        item = created["subscription"]
        sid = item["subscription_id"]
        if save_after_create:
            await save_directory(client, media_type)
        added = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, added["revision"], "activate")
        accepted = await commands.run(actor, sid, active["revision"], "run")
        await save_directory(client, media_type, "changed-after-acceptance")

    async with subscription_app(path, drive) as (runtime, _):
        now = [runtime.jobs.clock()]
        final = await advance_job(runtime.runner, runtime.jobs, accepted.job_id, now=now)
        assert final["state"] == "succeeded", (final["error"], final["result"])
        suffix = "Feature.2024.mkv" if media_type == "movie" else "Season 01/Feature.S01E01.mkv"
        assert drive_path(drive, binding, "received") == f"Library/国产/精选/Feature (2024)/{suffix}"
        assert final["result"]["counts"]["verified"] == 1
        assert drive.receives == 1
        before = len([call for call in drive.calls if call[0] in {"rename", "move"}])
        commands = runtime.subscription_commands
        item = await commands.get(actor, sid)
        active = await commands.resume(actor, sid, item["revision"], "reactivate")
        repeated = await commands.run(actor, sid, active["revision"], "run-again")
        final = await advance_job(runtime.runner, runtime.jobs, repeated.job_id, now=now)
        assert final["state"] == "succeeded", final
        assert drive.receives == 1
        assert len([call for call in drive.calls if call[0] in {"rename", "move"}]) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(("organize", "rule_type", "expected"), [(False, "movie", False), (None, None, False), (None, "tv", False), (True, None, True)])
async def test_explicit_organization_and_absent_or_other_media_rules_are_frozen(tmp_path, organize, rule_type, expected):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = ReceivingDrive("movie")
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"search": {"sources": [{"id": "manual", "enabled": True}]}}, "test")
        if rule_type:
            await save_directory(client, rule_type)
        commands = runtime.subscription_commands
        item = (
            await commands.create(
                actor,
                {
                    "media_type": "movie",
                    "tmdb_id": 42,
                    "title": "Feature",
                    "lifecycle": "paused",
                    "target": {"binding_id": binding, "root_id": "0"},
                    "policy": {"organize": organize},
                },
                "create",
            )
        )["subscription"]
        sid = item["subscription_id"]
        added = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, added["revision"], "activate")
        accepted = await commands.run(actor, sid, active["revision"], "run")
        await save_directory(client, "movie", "changed-after-acceptance")
        stored = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (accepted.job_id,))
        assert json.loads(stored[0])["subscription"]["policy"]["organize"] is expected
        assert (await commands.get(actor, sid))["policy"]["organize"] is organize
        final = await advance_job(runtime.runner, runtime.jobs, accepted.job_id)
        assert final["state"] == "succeeded", (final["error"], final["result"])
        expected_path = "Feature (2024)/Feature (2024).mkv" if expected else drive.filename
        assert drive_path(drive, binding, "received") == expected_path


@pytest.mark.asyncio
@pytest.mark.parametrize("absolute", [False, True])
async def test_organized_refetch_preserves_old_delivery_until_new_version_is_verified(tmp_path, monkeypatch, absolute):
    from dataclasses import replace

    class Drive(ReceivingDrive):
        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.receives += 1
            self.add(CloudEntry(binding_id, str(self.receives), parent_id, self.filename, False, 100, str(self.receives) * 40, None, 1))

        async def expand(self, *args, **kwargs):
            result = await super().expand(*args, **kwargs)
            return replace(result, candidates=(replace(result.candidates[0], expected_sha1=str(self.receives + 1) * 40),))

    path = tmp_path / "refetch.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = Drive("movie")
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, 1))
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"subscription_defaults": {"target": {"binding_id": binding, "root_id": "library"}}}, "test")
        await save_directory(client, "movie", "/Movies" if absolute else "国产/精选")
        commands = runtime.subscription_commands
        row = (await commands.create(actor, {"media_type": "movie", "tmdb_id": 42, "title": "Feature", "lifecycle": "paused"}, "create"))["subscription"]
        sid = row["subscription_id"]
        source = await commands.add_source(actor, sid, row["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, source["revision"], "activate")
        first = await commands.run(actor, sid, active["revision"], "initial")
        now = [runtime.jobs.clock()]
        result = await advance_job(runtime.runner, runtime.jobs, first.job_id, now=now)
        assert result["state"] == "succeeded", result
        old_path = drive_path(drive, binding, "1")
        current = await commands.get(actor, sid)
        response = await client.post(
            f"/api/media/subscriptions/{sid}/refetch", json={"expected_revision": current["revision"]}, headers={"Idempotency-Key": "refetch"}
        )
        assert response.status_code == 202, response.text
        refetch = response.json()["data"]["job_id"]
        result = await advance_job(runtime.runner, runtime.jobs, refetch, now=now)
        assert result["state"] == "succeeded", result
        assert drive_path(drive, binding, "1") == old_path
        assert ".refetch-" in drive_path(drive, binding, "2")
        cleanup = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind='subscription.cleanup'", (refetch,))
        assert cleanup

        async def verify_binding(binding_id):
            return (await runtime.library.binding(binding_id)).principal_digest

        monkeypatch.setattr(drive, "verify_binding", verify_binding)

        async def delete(binding, file_id, key):
            assert file_id == "1"
            assert (binding, "2") in drive.entries
            del drive.entries[binding, file_id]

        monkeypatch.setattr(drive, "delete", delete, raising=False)
        done = await advance_job(runtime.runner, runtime.jobs, cleanup[0], now=now)
        assert done["state"] == "succeeded", done
        assert drive_path(drive, binding, "2") == old_path

        from services.media_workflows.subscriptions.inventory import InventoryStore

        current = await commands.get(actor, sid)
        observed = await InventoryStore(runtime.db).inspect(current, drive=drive)
        assert {row["file_id"] for row in observed.satisfying.values()} == {"2"}


@pytest.mark.asyncio
async def test_subscription_absolute_destination_is_inventory_only_for_its_confirmed_original_target(tmp_path):
    from services.media_workflows.subscriptions.inventory import InventoryStore

    path = tmp_path / "absolute-subscription.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = ReceivingDrive("movie")
    actor = operator()
    async with subscription_app(path, drive) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, 1))
        drive.add(CloudEntry(binding, "other", "0", "Other", True, 0, None, None, 1))
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"subscription_defaults": {"target": {"binding_id": binding, "root_id": "library"}}}, "test")
        await save_directory(client, "movie", "/Movies")
        commands = runtime.subscription_commands
        item = (await commands.create(actor, {"media_type": "movie", "tmdb_id": 42, "title": "Feature", "lifecycle": "paused"}, "create"))["subscription"]
        sid = item["subscription_id"]
        source = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, source["revision"], "activate")
        receipt = await commands.run(actor, sid, active["revision"], "run")
        now = [runtime.jobs.clock()]
        done = await advance_job(runtime.runner, runtime.jobs, receipt.job_id, now=now)
        assert done["state"] == "succeeded" and done["result"]["counts"]["verified"] == 1, done
        assert drive_path(drive, binding, "received") == "Movies/Feature (2024)/Feature.2024.mkv"
        current = await commands.get(actor, sid)
        assert (await InventoryStore(runtime.db).inspect(current, drive=drive)).satisfying
        active = await commands.resume(actor, sid, current["revision"], "activate-again")
        repeated = await commands.run(actor, sid, active["revision"], "run-again")
        done = await advance_job(runtime.runner, runtime.jobs, repeated.job_id, now=now)
        assert done["state"] == "succeeded" and done["result"]["counts"]["verified"] == 1 and drive.receives == 1, done
        other = {**current, "target": {"binding_id": binding, "root_id": "other"}}
        assert not (await InventoryStore(runtime.db).inspect(other, drive=drive)).satisfying
        from dataclasses import replace

        service_root = drive.entries[binding, "received"].parent_id
        drive.add(replace(drive.entries[binding, service_root], parent_id="other"))
        assert not (await InventoryStore(runtime.db).inspect(current, drive=drive)).satisfying


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["raw", "organized"])
async def test_absolute_subscription_delivery_generates_strm_with_root_mapping(tmp_path, mode):
    from services.media_workflows.stores.strm import StrmProfile, StrmStore

    path = tmp_path / "absolute-strm.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = ReceivingDrive("movie")
    actor = operator()
    async with subscription_app(path, drive, allowed_roots=[tmp_path]) as (runtime, client):
        binding = (await runtime.library.confirm_binding(None, "fixture", "fixture:115")).binding_id
        drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, 1))
        profile = await StrmStore(runtime.db).create(
            StrmProfile(binding_id=binding, cloud_root_id="0", output_root=str(tmp_path / "strm"), base_url="https://example.test", name="Library", mode=mode)
        )
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, 1, {"subscription_defaults": {"target": {"binding_id": binding, "root_id": "library"}}}, "test")
        await save_directory(client, "movie", "/Movies")
        commands = runtime.subscription_commands
        item = (
            await commands.create(
                actor,
                {
                    "media_type": "movie",
                    "tmdb_id": 42,
                    "title": "Feature",
                    "lifecycle": "paused",
                    "strm_profile_id": profile["profile_id"],
                    "policy": {"generate_strm": True},
                },
                "create",
            )
        )["subscription"]
        sid = item["subscription_id"]
        source = await commands.add_source(actor, sid, item["revision"], "https://115.com/s/synthetic", None, "source")
        active = await commands.resume(actor, sid, source["revision"], "activate")
        receipt = await commands.run(actor, sid, active["revision"], "run")
        now = [runtime.jobs.clock()]
        done = await advance_job(runtime.runner, runtime.jobs, receipt.job_id, now=now)
        assert done["state"] == "succeeded" and done["result"]["committed_artifacts"] == 1, done
        paths = list((tmp_path / "strm").rglob("*.strm"))
        assert len(paths) == 1 and "/Movies/Feature (2024)/" in str(paths[0])
