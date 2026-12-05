from dataclasses import replace
from types import SimpleNamespace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage, EpisodeKey
from domain.media_workflows.models import CommandContext, JobCommand
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


def test_future_and_unknown_total_do_not_complete():
    from services.media_workflows.subscriptions.inventory import missing_episodes, plan_inventory

    first = EpisodeKey("tv", 99, 1, 1)
    future = EpisodeKey("tv", 99, 1, 2)
    unknown = EpisodeKey("tv", 99, 1, 3)
    progress = plan_inventory(
        {"mode": "all", "include_specials": False},
        {first: 10, future: 30, unknown: None},
        verified=frozenset({first}),
        now_ms=20,
        ended=True,
        total_known=False,
    )
    assert progress.wanted == frozenset({first})
    assert progress.waiting == frozenset({future, unknown})
    assert progress.completion == "unknown"
    assert missing_episodes(frozenset({first, future}), frozenset({first})) == frozenset({future})


@pytest.mark.asyncio
async def test_inventory_reuses_qualified_owned_variants_only(strm_db):
    from services.media_workflows.subscriptions.inventory import InventoryStore

    db, _, _ = strm_db
    await db.execute("UPDATE mw_cloud_files SET name='Film.1080p.mkv' WHERE file_id='file'")
    await db.execute("UPDATE mw_cloud_files SET name='Film.other.mp4',state='unknown' WHERE file_id='second'")
    for file_id in ("file", "second"):
        await db.execute(
            "INSERT INTO mw_episode_files(binding_id,file_id,media_type,tmdb_id,season,episode,verified_at_ms) VALUES ('binding',?,'tv',99,1,1,1)",
            (file_id,),
        )
    subscription = {
        "tmdb_id": 99,
        "media_type": "tv",
        "target": {"binding_id": "binding", "root_id": "root"},
        "selection": {"mode": "all", "include_specials": False},
        "policy": {"quality": {"min_resolution": "1080p"}},
    }
    episode = EpisodeKey("tv", 99, 1, 1)
    inventory = InventoryStore(db)
    data = await inventory.inspect(subscription)
    assert data.satisfying[episode]["file_id"] == "file"
    higher = await inventory.inspect({**subscription, "policy": {"quality": {"min_resolution": "2160p"}}})
    assert episode not in higher.satisfying
    assert episode in higher.unknown


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("legacy_filter", "expected_files"),
    [({}, {"file"}), ({"video_extensions": None}, {"file"}), ({"video_extensions": ["MP4"]}, set())],
    ids=["inherited", "null-inherits", "explicit-filter"],
)
async def test_imported_extension_filter_preserves_reusable_inventory(strm_db, legacy_filter, expected_files):
    from services.media_workflows.library.legacy_import import normalize_import_subscription
    from services.media_workflows.subscriptions.inventory import InventoryStore

    db, _, _ = strm_db
    await db.execute("UPDATE mw_cloud_files SET name='Show.S01E01.1080p.mkv' WHERE file_id='file'")
    await db.execute(
        "INSERT INTO mw_episode_files(binding_id,file_id,media_type,tmdb_id,season,episode,verified_at_ms) VALUES ('binding','file','tv',99,1,1,1)"
    )
    subscription = normalize_import_subscription(
        {
            "id": "legacy-show",
            "media_type": "tv",
            "tmdb_id": 99,
            "title": "Show",
            "cloud_account_id": "legacy-account",
            "root_id": "root",
            **legacy_filter,
        },
        {"legacy-account": "binding"},
    )

    inventory = await InventoryStore(db).inspect(subscription)

    assert {file["file_id"] for file in inventory.satisfying.values()} == expected_files
    assert not inventory.unknown


@pytest.mark.asyncio
@pytest.mark.parametrize("sha1", ["a" * 40, None], ids=["digest", "modification-time"])
async def test_incomplete_scan_cannot_reuse_a_changed_file_with_the_same_verification_time(strm_db, sha1):
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.analyzer import Analyzer
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.subscriptions.inventory import InventoryStore

    db, _, _ = strm_db
    jobs = JobStore(db, clock=lambda: 1000)
    library = LibraryStore(db, jobs)
    analyses = AnalysisStore(db, jobs)
    drive = FakeDrive()
    drive.add(CloudEntry("binding", "root", "0", "Library", True, 0, None, None, None))
    original = CloudEntry("binding", "file", "root", "Example.S01E01.1080p.[tmdb-99].mkv", False, 100, sha1, None, 1)
    drive.add(original)

    async def details(media_type, tmdb_id):
        assert media_type == "tv" and tmdb_id == 99
        return {"id": tmdb_id, "name": "Example", "first_air_date": "2024-02-14"}

    registry = JobRegistry()
    registry.register("library.scan", Scanner(library, drive).handle)
    registry.register("library.analyze", Analyzer(analyses, MediaMatcher(SimpleNamespace(details=details))).handle)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=10000, heartbeat_ms=1000)

    async def run_job(kind, key, args):
        context = CommandContext("admin:test", "admin_api", key, "trace", "native:test")
        receipt = await jobs.create(JobCommand(kind, "root", key, args, 1, "library:default", context))
        assert await runner.run_once()
        return await jobs.get(receipt.job_id)

    scan_args = {"binding_id": "binding", "root_id": "root", "recursive": True}
    scan = await run_job("library.scan", "complete", scan_args)
    assert scan["state"] == "succeeded"
    analysis = await run_job("library.analyze", "analyze", {"snapshot_id": scan["result"]["snapshot_id"], "mode": "tmdb"})
    assert analysis["state"] == "succeeded"
    analysis_id = analysis["result"]["analysis_id"]
    analysis_view = await analyses.get(analysis_id)
    async with db.transaction() as tx:
        await analyses.confirm_in(tx, analysis_id, analysis_view["revision"])
    subscription = {
        "tmdb_id": 99,
        "media_type": "tv",
        "target": {"binding_id": "binding", "root_id": "root"},
        "selection": {"mode": "all", "include_specials": False},
        "policy": {"quality": {"min_resolution": "1080p"}},
    }
    episode = EpisodeKey("tv", 99, 1, 1)
    inventory = InventoryStore(db)
    before = await inventory.inspect(subscription, drive=drive)
    assert before.satisfying[episode]["file_id"] == original.file_id

    changed = replace(original, sha1="b" * 40) if sha1 else replace(original, modified_at_ms=2)
    drive.add(changed)
    drive.pages["binding", "root", None] = DirectoryPage((changed,), "next", False)
    drive.pages["binding", "root", "next"] = MediaWorkflowError("SCAN_INCOMPLETE", "missing page")
    partial = await run_job("library.scan", "partial", scan_args)
    assert (await library.get_snapshot(partial["result"]["snapshot_id"]))["state"] == "incomplete"

    after = await inventory.inspect(subscription, drive=drive)
    assert episode not in after.satisfying
    assert episode in after.unknown
