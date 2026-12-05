import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from domain.media_workflows.library import CloudEntry, EpisodeKey
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.parametrize(
    ("verified", "artifacts", "required_artifacts", "failed", "unknown", "state"),
    [
        (1, 1, 2, 0, 1, "reconciling"),
        (2, 1, 2, 0, 0, "partial_success"),
        (2, 2, 2, 0, 0, "succeeded"),
        (0, 0, 0, 1, 0, "failed"),
    ],
)
def test_verified_media_and_artifacts_are_independent(verified, artifacts, required_artifacts, failed, unknown, state):
    from application.usecases.media_workflows.subscription_finalize import summarize_run

    assert summarize_run(verified=verified, artifacts=artifacts, required_artifacts=required_artifacts, failed=failed, unknown=unknown) == state


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        "deleted",
        "moved",
        "renamed",
        "same_content",
        "unavailable",
        "alternative",
        "parent_moved",
        "parent_disappeared",
        "file_deleted_during_walk",
        "parent_missing",
        "parent_cycle",
        "parent_wrong_identity",
    ],
)
async def test_subscription_checks_delivered_episode_on_the_next_run(strm_db, monkeypatch, change):
    from tests.integration.media_workflows.test_subscription_api import operator

    name = "Show.S01E01.2160p.mkv"
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": (name, (1,))}, (-1, -1))
    actor = operator()
    item = await _activate_manual_subscription(
        commands,
        actor,
        {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}},
        {"quality": {"min_resolution": "2160p"}},
    )
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first-inventory-check")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["result"]["counts"]["verified"] == 1
    original = await drive.stat("binding", "received-e01")
    episode = EpisodeKey("tv", 99, 1, 1)
    outside = CloudEntry("binding", "outside", "0", "Outside", True, 0, None, None, None)
    drive.add(outside)
    nested = replace(outside, file_id="nested", parent_id="root")
    broken_parent = change in {"parent_missing", "parent_cycle", "parent_wrong_identity"}
    _change_delivered_file(drive, change, original, outside)
    if broken_parent or change in {"parent_moved", "parent_disappeared", "file_deleted_during_walk"}:
        await _nest_delivered_file(commands, drive, monkeypatch, change, original, nested, outside, episode, now)
    alternative, unrelated = await _record_other_versions(commands, drive, change, original, episode, now)
    drive.sources["e01"] = replace(drive.sources["e01"], file_id="repaired-e01")
    drive.calls.clear()
    second = await commands.run(actor, item["subscription_id"], item["revision"], "next-inventory-check")
    await _run_through_inventory_outage(commands, drive, runner, monkeypatch, change, broken_parent, original, nested, second)
    result = await _finish_subscription(runner, commands.jobs, second.job_id, now)
    assert result["state"] == "succeeded", result
    assert result["result"]["counts"] == {"wanted": 1, "verified": 1, "waiting": 0, "unknown": 0, "missing": 0, "failed": 0}
    assert ("stat", "binding", original.file_id) in drive.calls
    if change == "alternative":
        assert ("stat", "binding", alternative.file_id) in drive.calls
    assert ("stat", "binding", unrelated.file_id) not in drive.calls
    if change == "parent_disappeared":
        await _assert_parent_disappeared_keeps_inventory(commands, drive, item, second, result, original, episode, now)
    if broken_parent or change in {"alternative", "same_content", "unavailable", "parent_disappeared"}:
        assert not any(call[0] in {"receive", "move"} for call in drive.calls)
    else:
        assert (await drive.stat("binding", "repaired-e01")).parent_id == "root"
        assert [call[1] for call in drive.calls if call[0] == "receive"] == ["e01"]


def _change_delivered_file(drive, change, original, outside):
    if change in {"deleted", "alternative"}:
        del drive.entries["binding", original.file_id]
    if change == "moved":
        drive.add(replace(original, parent_id=outside.file_id))
    if change == "renamed":
        drive.add(replace(original, name="Other.2160p.mkv", sha1="a" * 40))
    if change == "same_content":
        drive.add(replace(original, name="Renamed.mkv"))


async def _nest_delivered_file(commands, drive, monkeypatch, change, original, nested, outside, episode, now):
    """Record the delivered file under a nested directory, then move, break or remove that directory as ``change`` says."""
    from application.usecases.media_workflows.transfer_jobs import record_inventory_file

    drive.add(nested)
    old = replace(original, parent_id=nested.file_id)
    drive.add(old)
    await commands.db.execute(
        "INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms,state) VALUES (?,?,?,?,1,0,?,'present')",
        (nested.binding_id, nested.file_id, nested.parent_id, nested.name, now[0]),
    )
    async with commands.db.transaction() as tx:
        await record_inventory_file(tx, old, (episode,), now[0])
    if change == "parent_moved":
        drive.add(replace(nested, parent_id=outside.file_id))
    elif change == "parent_cycle":
        drive.add(replace(nested, parent_id=nested.file_id))
    elif change == "parent_wrong_identity":
        drive.entries[nested.binding_id, nested.file_id] = replace(nested, binding_id="other-binding")
    elif change == "parent_missing":
        del drive.entries[nested.binding_id, nested.file_id]
    else:
        moved = replace(nested, file_id="new-parent", name="New parent")
        drive.add(moved)
        monkeypatch.setattr(drive, "stat", _moving_parent_stat(drive, drive.stat, change, nested, old, moved))


def _moving_parent_stat(drive, stat, change, nested, old, moved):
    """A ``drive.stat`` that moves the file to ``moved`` (or deletes it) while its old parent is being read."""

    async def move_during_parent_stat(binding, file_id):
        if file_id == nested.file_id:
            drive.entries.pop((binding, file_id), None)
            if change == "file_deleted_during_walk":
                drive.entries.pop((binding, old.file_id), None)
            else:
                drive.add(replace(old, parent_id=moved.file_id))
        return await stat(binding, file_id)

    return move_during_parent_stat


async def _record_other_versions(commands, drive, change, original, episode, now):
    """An alternative copy of the episode (only for ``alternative``) and a file outside the selection, both in the inventory."""
    from application.usecases.media_workflows.transfer_jobs import record_inventory_file

    alternative = replace(original, file_id="alternate", name="Show.S01E01.2160p.HEVC.mkv")
    if change == "alternative":
        drive.add(alternative)
        async with commands.db.transaction() as tx:
            await record_inventory_file(tx, alternative, (episode,), now[0])
    unrelated = replace(original, file_id="outside-selection", name="Show.S01E02.2160p.mkv")
    drive.add(unrelated)
    async with commands.db.transaction() as tx:
        await record_inventory_file(tx, unrelated, (replace(episode, episode=2),), now[0])
    return alternative, unrelated


async def _run_through_inventory_outage(commands, drive, runner, monkeypatch, change, broken_parent, original, nested, second):
    """With the file unreachable or its parent broken, the run waits for a retry and neither receives nor moves anything."""
    from domain.media_workflows.errors import MediaWorkflowError

    if change == "unavailable":
        stat = drive.stat

        async def unreachable(binding, file_id):
            if file_id == original.file_id:
                raise MediaWorkflowError("UPSTREAM_ERROR", "drive unavailable", retryable=True)
            return await stat(binding, file_id)

        with monkeypatch.context() as outage:
            outage.setattr(drive, "stat", unreachable)
            assert await runner.run_once()
    elif broken_parent:
        assert await runner.run_once()
        assert drive.calls.count(("stat", "binding", original.file_id)) == 2
        drive.add(nested)
    if change == "unavailable" or broken_parent:
        pending = await commands.jobs.get(second.job_id)
        assert pending["state"] == "waiting_retry", pending
        assert pending["error"]["code"] == "INVENTORY_UNAVAILABLE"
        assert not any(call[0] in {"receive", "move"} for call in drive.calls)


async def _assert_parent_disappeared_keeps_inventory(commands, drive, item, second, result, original, episode, now):
    from services.media_workflows.subscriptions.inventory import InventoryStore

    initial = await commands.db.fetchone(
        "SELECT json_array_length(checkpoint_json,'$.verified') FROM mw_job_steps WHERE job_id=? AND step_key='inventory'",
        (second.job_id,),
    )
    assert initial[0] == 1
    assert result["result"]["outcome"] == "no_update"
    assert ("stat", "binding", "new-parent") in drive.calls
    assert drive.calls.count(("stat", "binding", original.file_id)) >= 2
    await commands.db.execute(
        "INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms,state) VALUES ('binding','root','0','Root',1,0,?,'present')",
        (now[0],),
    )
    account_root = {**item, "target": {"binding_id": "binding", "root_id": "0"}}
    all_files = await InventoryStore(commands.db).inspect(account_root, drive=drive, required={episode})
    assert all_files.satisfying[episode]["file_id"] == original.file_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "repair_needed", "media_type"),
    [("raw", False, "movie"), ("raw", True, "movie"), ("organized", False, "movie"), ("organized", True, "movie"), ("raw", False, "tv")],
)
async def test_subscription_runs_actual_acquisition_then_strm_and_outbox_once(strm_db, tmp_path, mode, repair_needed, media_type, monkeypatch):
    from tests.integration.media_workflows.test_subscription_api import operator

    wired = await _wire_film_run(strm_db, tmp_path, mode, repair_needed, media_type, monkeypatch)
    commands, db, drive, jobs, now, runner = wired.commands, wired.db, wired.drive, wired.jobs, wired.now, wired.runner
    actor = operator()
    item = (
        await commands.create(
            actor,
            {
                "media_type": media_type,
                "selection": {"mode": "explicit", "seasons": [0]} if media_type == "tv" else {},
                "tmdb_id": 99,
                "title": "Film",
                "target": {"binding_id": "binding", "root_id": "root"},
                "lifecycle": "paused",
                "strm_profile_id": wired.profile["profile_id"],
                "policy": {
                    "search_sources": ["manual"],
                    "generate_strm": True,
                    "pause_when_complete": media_type == "tv",
                    "postprocess": {"emby_refresh": True, "notify": True},
                },
            },
            "create",
        )
    )["subscription"]
    key = item["subscription_id"]
    await commands.add_source(actor, key, 1, "https://115.com/s/synthetic", None, "pick")
    resumed = await commands.resume(actor, key, 2, "resume")
    first = await commands.run(actor, key, resumed["revision"], "first")
    if repair_needed:
        first = await _retry_after_failed_grant(runner, db, jobs, now, first)
    result = await _complete(runner, jobs, now, first)
    if mode == "organized":
        assert (await db.fetchone("SELECT count(*) FROM mw_analyses WHERE confirmed_revision=revision"))[0] >= 2
    assert result["committed_artifacts"] == 1 and result["verified_files"] == 1, result
    assert (await jobs.get(first.job_id))["effects"] == {"verified_files": 1, "committed_artifacts": 1, "unknown_operations": 0}
    expected = "Film (2023).strm" if mode == "organized" else drive.name.removesuffix(".mkv") + ".strm"
    assert (tmp_path / "strm" / expected).is_file()
    outbox_query = "SELECT job_id,kind,json_extract(payload_json,'$.kind') FROM mw_outbox WHERE subscription_id=? ORDER BY source_event_id,kind"
    expected_outbox = [
        (None, "notify", "media.subscription.created"),
        (None, "notify", "media.subscription.updated"),
        (None, "notify", "media.subscription.resumed"),
        *([(first.job_id, "emby.refresh", "media.subscription.failed"), (first.job_id, "notify", "media.subscription.failed")] if repair_needed else []),
        (first.job_id, "emby.refresh", None),
        (first.job_id, "notify", None),
    ]
    assert [tuple(row) for row in await db.fetchall(outbox_query, (key,))] == expected_outbox
    items = (await commands.items(actor, key))["items"]
    assert {(row["season"], row["episode"], row["acquisition_state"]) for row in items} == {
        (episode.season, episode.episode, "verified") for episode in wired.requested
    }
    assert len({row["artifact_id"] for row in items}) == 1
    if media_type == "tv":
        paused = await commands.get(actor, key)
        assert paused["lifecycle"] == "paused" and paused["revision"] == resumed["revision"] + 1
        resumed = await commands.resume(actor, key, paused["revision"], "run-again")
        expected_outbox.append((None, "notify", "media.subscription.resumed"))
    await _complete(runner, jobs, now, await commands.run(actor, key, resumed["revision"], "second"))
    assert drive.moves == 1 and drive.receives == 1
    assert [tuple(row) for row in await db.fetchall(outbox_query, (key,))] == expected_outbox


class _FilmMetadata:
    async def details(self, media_type, tmdb_id):
        if media_type == "movie":
            return {"id": tmdb_id, "title": "Film", "release_date": "2023-01-01"}
        return {
            "id": tmdb_id,
            "name": "Film",
            "first_air_date": "2023-01-01",
            "status": "Ended",
            "seasons": [{"season_number": 0, "episode_count": 2}, {"season_number": 1, "episode_count": 1}],
        }

    async def season(self, tmdb_id, season):
        assert season == 0
        return {"episodes": [{"episode_number": episode, "air_date": "2023-01-01"} for episode in (1, 2)]}


def _single_file_share(drive, requested):
    """``expand_share`` for a share holding one file that covers ``requested``."""
    from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
    from domain.media_workflows.library import MediaEvidence

    async def expand(hit, deadline, max_candidates, *, query):
        return ExpandedShare(
            (
                SourceCandidate(
                    "file",
                    "pan115",
                    {"file_id": "share-file", "name": drive.name},
                    hit.secret_ref,
                    MediaEvidence("Film", 2023, requested, {}, 1, ()),
                    5,
                    drive.digest,
                    hit.provenance,
                ),
            ),
            True,
            None,
            None,
        )

    return expand


def _fail_first_grant(monkeypatch, grants):
    """The first grant fails as if grant storage were unavailable; later grants are issued normally."""
    from domain.media_workflows.errors import MediaWorkflowError

    original_issue = grants.issue

    async def one_failed_grant(*args, **kwargs):
        monkeypatch.setattr(grants, "issue", original_issue)
        raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "grant storage unavailable before STRM write")

    monkeypatch.setattr(grants, "issue", one_failed_grant)


async def _wire_film_run(strm_db, tmp_path, mode, repair_needed, media_type, monkeypatch):
    """A manual-source subscription pipeline with real transfer, STRM and outbox stores around a receiving fake drive."""
    from application.usecases.media_workflows.search import SearchUsecase
    from application.usecases.media_workflows.strm import StrmHandlers
    from application.usecases.media_workflows.subscription_pipeline import SubscriptionPipeline
    from application.usecases.media_workflows.transfer_jobs import TransferCoordinator
    from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
    from integrations.media_workflows.search_sources import BuiltinSearchSources
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.staging import StagingService
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.config import ConfigStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.receipts import ReceiptStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter
    from services.media_workflows.subscriptions.inventory import InventoryStore
    from tests.integration.media_workflows.test_subscription_api import make_commands
    from tests.integration.media_workflows.test_subscription_crash_recovery import ReceivingDrive

    commands = await make_commands(strm_db, source_available=lambda source: source == "manual")
    db, secrets, _ = strm_db
    drive = ReceivingDrive()
    if media_type == "tv":
        drive.name = "Film.S00E01-E02.mkv"
    requested = (EpisodeKey("movie", 99, -1, -1),) if media_type == "movie" else tuple(EpisodeKey("tv", 99, 0, episode) for episode in (1, 2))
    commands.drive = drive
    now = [commands.jobs.clock()]
    commands.jobs.clock = lambda: now[0]
    jobs = commands.jobs
    receipts = ReceiptStore(db, jobs)
    coordinator = TransferCoordinator(
        jobs, receipts, drive, secrets, StagingService(drive, jobs, receipts), receive_factory=Pan115ReceiveAdapter, capacity=commands.check_capacity
    )
    expand = _single_file_share(drive, requested)
    search = SearchUsecase(ConfigStore(db), jobs, commands.requests, secrets, builtin_sources=BuiltinSearchSources(secrets), expand_share=expand)
    pipeline = SubscriptionPipeline(
        jobs,
        commands.store,
        InventoryStore(db),
        _FilmMetadata(),
        search,
        coordinator,
        None,
        drive,
        OutboxStore(db),
        space_guard=commands.check_capacity,
    )
    roots = StrmStore(db)
    grants = GrantService(db, secrets)
    if repair_needed:
        _fail_first_grant(monkeypatch, grants)
    writer = ArtifactWriter(db, jobs, (tmp_path,), grants)
    analyses = AnalysisStore(db, jobs)
    generator = StrmGenerator(db, roots, writer, grants, drive, analyses=analyses)
    profile = await roots.create(
        StrmProfile(
            name="Films",
            binding_id="binding",
            cloud_root_id="root",
            output_root=str(tmp_path / "strm"),
            base_url="https://media.example.test",
            mode=mode,
            **({} if repair_needed else {"filename_template": "{title} ({year})"}),
        )
    )
    registry = JobRegistry()
    coordinator.register(registry)
    pipeline.register(registry)
    StrmHandlers(generator, StrmCleanup(db, writer, grants, drive), PlanStore(db), OutboxStore(db)).register(registry)
    runner = JobRunner(jobs, registry, worker_id="test", lease_ms=120_000, heartbeat_ms=1000)
    return SimpleNamespace(commands=commands, db=db, drive=drive, jobs=jobs, now=now, runner=runner, profile=profile, requested=requested)


async def _complete(runner, jobs, now, receipt, expected_state="succeeded"):
    for _ in range(25):
        worked = await runner.run_once()
        job = await jobs.get(receipt.job_id)
        if job["state"] in {"succeeded", "partial_success", "failed", "waiting_review"}:
            assert job["state"] == expected_state, job
            return job["result"]
        if not worked:
            now[0] += 5000
    pytest.fail("subscription did not reach a terminal state")


async def _retry_after_failed_grant(runner, db, jobs, now, first):
    """The failed grant leaves the first run partial and notified; a retry keeps the effects it already recorded."""
    interrupted = await _complete(runner, jobs, now, first, "partial_success")
    assert interrupted["verified_files"] == 1 and interrupted["committed_artifacts"] == 0
    reason = await db.fetchone("SELECT json_extract(payload_json,'$.error_code') FROM mw_outbox WHERE job_id=? AND kind='notify'", (first.job_id,))
    assert reason[0] == "CREDENTIAL_UNAVAILABLE"
    failed = await jobs.get(first.job_id)
    expected_effects = {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
    assert failed["effects"] == expected_effects
    first = await jobs.retry(first.job_id, failed["revision"])
    retried = await jobs.get(first.job_id)
    assert retried["result"] is None and retried["effects"] == expected_effects
    return first


class SubscriptionDrive(FakeDrive):
    def __init__(self, sources):
        super().__init__()
        self.add(CloudEntry("binding", "root", "0", "Root", True, 0, None, None, None))
        self.sources = {
            key: CloudEntry("binding", f"received-{key}", "source", name, False, 5, hashlib.sha1(key.encode()).hexdigest(), None, None)
            for key, (name, _) in sources.items()
        }

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        self.calls.append(("receive", source_file_id))
        self.add(replace(self.sources[source_file_id], parent_id=parent_id))


async def _wire_manual_subscription(strm_db, sources, air_offsets):
    from application.usecases.media_workflows.search import SearchUsecase
    from application.usecases.media_workflows.subscription_pipeline import SubscriptionPipeline
    from application.usecases.media_workflows.transfer_jobs import TransferCoordinator
    from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
    from domain.media_workflows.library import MediaEvidence
    from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
    from integrations.media_workflows.search_sources import BuiltinSearchSources
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.parser import parse_media_name
    from services.media_workflows.library.staging import StagingService
    from services.media_workflows.stores.config import ConfigStore
    from services.media_workflows.stores.outbox import OutboxStore
    from services.media_workflows.stores.receipts import ReceiptStore
    from services.media_workflows.subscriptions.inventory import InventoryStore
    from tests.integration.media_workflows.test_subscription_api import make_commands

    class Metadata:
        async def details(self, media_type, tmdb_id):
            return {
                "id": tmdb_id,
                "name": "Show",
                "first_air_date": "2024-12-01",
                "status": "Returning Series",
                "seasons": [{"season_number": 1, "episode_count": len(air_dates)}],
            }

        async def season(self, tmdb_id, season):
            assert (tmdb_id, season) == (99, 1)
            return {"episodes": [{"episode_number": number, "air_date": air_date} for number, air_date in enumerate(air_dates, 1)]}

    async def expand(hit, deadline, max_candidates, *, query):
        candidates = []
        for source_id, (name, episodes) in sources.items():
            target = drive.sources[source_id]
            evidence = MediaEvidence("Show", 2024, tuple(EpisodeKey("tv", 99, 1, episode) for episode in episodes), parse_media_name(name).quality, 1, ())
            candidates.append(
                SourceCandidate(source_id, "pan115", {"file_id": source_id, "name": name}, hit.secret_ref, evidence, target.size, target.sha1, hit.provenance)
            )
        return ExpandedShare(tuple(candidates), True, None, None)

    db, secrets, _ = strm_db
    commands = await make_commands(strm_db, source_available=lambda source: source == "manual")
    commands.drive = drive = SubscriptionDrive(sources)
    jobs = commands.jobs
    now = [jobs.clock()]
    today = datetime.fromtimestamp(now[0] / 1000, UTC).date()
    air_dates = tuple((today + timedelta(days=offset)).isoformat() for offset in air_offsets)
    jobs.clock = lambda: now[0]
    receipts = ReceiptStore(db, jobs)
    transfers = TransferCoordinator(
        jobs, receipts, drive, secrets, StagingService(drive, jobs, receipts), receive_factory=Pan115ReceiveAdapter, capacity=commands.check_capacity
    )
    pipeline = SubscriptionPipeline(
        jobs,
        commands.store,
        InventoryStore(db),
        Metadata(),
        SearchUsecase(ConfigStore(db), jobs, commands.requests, secrets, builtin_sources=BuiltinSearchSources(secrets), expand_share=expand),
        transfers,
        None,
        drive,
        OutboxStore(db),
        space_guard=commands.check_capacity,
    )
    registry = JobRegistry()
    transfers.register(registry)
    pipeline.register(registry)
    runner = JobRunner(jobs, registry, worker_id="acceptance", lease_ms=120_000, heartbeat_ms=1000)
    return commands, drive, runner, now


async def _activate_manual_subscription(commands, actor, selection, policy):
    from tests.integration.media_workflows.test_subscription_api import tv

    payload = {**tv(), "lifecycle": "paused", "selection": selection, "policy": {"search_sources": ["manual"], **policy}}
    item = (await commands.create(actor, payload, "create"))["subscription"]
    key = item["subscription_id"]
    await commands.add_source(actor, key, 1, "https://115.com/s/synthetic", None, "add")
    return await commands.resume(actor, key, 2, "activate")


async def _finish_subscription(runner, jobs, job_id, now):
    from domain.media_workflows.states import TERMINAL_JOB_STATES

    for _ in range(100):
        worked = await runner.run_once()
        job = await jobs.get(job_id)
        if job["state"] in TERMINAL_JOB_STATES:
            return job
        if not worked:
            now[0] += 5000
    pytest.fail(f"subscription did not finish: {job}")


@pytest.mark.asyncio
async def test_subscription_delivers_best_episode_across_discovery_sources(strm_db):
    from domain.media_workflows.search import ResourceProvenance
    from tests.integration.media_workflows.test_subscription_api import operator

    sources = {
        "tg1": ("Show.S01E01.1080p.mkv", (1,)),
        "tg2": ("Show.S01E02.2160p.mkv", (2,)),
        "pan1": ("Show.S01E01.2160p.mkv", (1,)),
        "pan2": ("Show.S01E02.1080p.mkv", (2,)),
    }
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    search = runner._registry.handler("subscription.run").__self__.search
    original_expand = search.expand_share

    async def expand(*args, **kwargs):
        result = await original_expand(*args, **kwargs)
        candidates = tuple(
            replace(row, provenance=(ResourceProvenance("manual" if row.candidate_id.startswith("tg") else "pansou", None, None, None, None, None),))
            for row in result.candidates
        )
        return replace(result, candidates=candidates)

    search.expand_share = expand
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    receipt = await commands.run(actor, item["subscription_id"], item["revision"], "best-across-sources")
    result = await _finish_subscription(runner, commands.jobs, receipt.job_id, now)
    assert result["state"] == "succeeded", result
    items = (await commands.items(actor, item["subscription_id"]))["items"]
    assert {row["episode"]: row["file_id"] for row in items} == {1: "received-pan1", 2: "received-tg2"}
    assert set(call for call in drive.calls if call[0] == "receive") == {("receive", "pan1"), ("receive", "tg2")}


@pytest.mark.asyncio
async def test_second_subscription_round_acquires_only_newly_aired_in_scope_quality_gaps(strm_db):
    from application.usecases.media_workflows.transfer_jobs import record_inventory_file
    from services.media_workflows.subscriptions.inventory import InventoryStore
    from tests.integration.media_workflows.test_subscription_api import operator

    sources = {
        "e02": ("Show.S01E02.2160p.mkv", (2,)),
        "e03": ("Show.S01E03.2160p.mkv", (3,)),
        "e04-low": ("Show.S01E04.1080p.mkv", (4,)),
        "e04-high": ("Show.S01E04.2160p.mkv", (4,)),
        "e05": ("Show.S01E05.2160p.mkv", (5,)),
        "e05-e06": ("Show.S01E05-E06.2160p.mkv", (5, 6)),
        "e06": ("Show.S01E06.2160p.mkv", (6,)),
        "e07": ("Show.S01E07.2160p.mkv", (7,)),
    }
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1, -1, 1, -1, 1, -1))
    actor = operator()
    item = await _activate_manual_subscription(
        commands,
        actor,
        {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 3, "max_episode": 6, "exclude_episodes": [5]}}},
        {"quality": {"min_resolution": "2160p"}},
    )
    key, revision = item["subscription_id"], item["revision"]
    db = commands.db
    low = CloudEntry("binding", "existing-1080p", "root", "Show.S01E04.1080p.mkv", False, 5, hashlib.sha1(b"existing-1080p").hexdigest(), None, None)
    e04 = EpisodeKey("tv", 99, 1, 4)
    drive.add(low)
    async with db.transaction() as tx:
        await record_inventory_file(tx, low, (e04,), now[0])
    inventory = InventoryStore(db)
    assert not (await inventory.inspect(item)).satisfying

    first = await commands.run(actor, key, revision, "first-window")
    finished = await _finish_subscription(runner, commands.jobs, first.job_id, now)
    assert finished["state"] == "succeeded", finished
    assert [call[1] for call in drive.calls if call[0] == "receive"] == ["e03"]
    first_items = (await commands.items(actor, key))["items"]
    assert {row["episode"]: row["acquisition_state"] for row in first_items} == {3: "verified", 4: "waiting", 6: "waiting"}

    now[0] += 86_400_000
    second = await commands.run(actor, key, revision, "second-window")
    assert second.job_id != first.job_id
    finished = await _finish_subscription(runner, commands.jobs, second.job_id, now)
    assert finished["state"] == "succeeded", finished
    assert finished["result"]["counts"] == {"wanted": 3, "verified": 3, "waiting": 0, "unknown": 0, "missing": 0, "failed": 0}
    assert sorted(call[1] for call in drive.calls if call[0] == "receive") == ["e03", "e04-high", "e06"]
    candidates = {row["candidate_id"]: row["reason_code"] for row in finished["result"]["search"]["candidates"]}
    assert candidates["e04-low"] == "QUALITY_RESOLUTION_BELOW_MINIMUM"
    assert candidates["e05-e06"] == "FILE_CROSSES_EPISODE_SELECTION"
    inventory_view = await inventory.inspect(item)
    assert {episode.episode: value["file_id"] for episode, value in inventory_view.satisfying.items()} == {
        3: "received-e03",
        4: "received-e04-high",
        6: "received-e06",
    }
    assert [file["file_id"] for file in inventory_view.other_versions[e04]] == [low.file_id]
    assert await drive.stat("binding", low.file_id) == low


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("free_before_write", "error"),
    [(1024, None), (1023, "TARGET_SPACE_LOW"), (OSError("capacity service unavailable"), "TARGET_SPACE_UNKNOWN")],
    ids=["at-threshold", "below-threshold", "read-failed"],
)
async def test_subscription_rechecks_capacity_before_first_cloud_write(strm_db, free_before_write, error):
    from tests.integration.media_workflows.test_subscription_api import operator

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    drive.free_bytes = 1024
    actor = operator()
    item = await _activate_manual_subscription(
        commands,
        actor,
        {"mode": "explicit", "seasons": [1]},
        {"space_guard": {"enabled": True, "min_free_bytes": 1024}, "postprocess": {"emby_refresh": True, "notify": True}},
    )
    job = await commands.run(actor, item["subscription_id"], item["revision"], "run")
    for _ in range(30):
        if not await runner.run_once():
            now[0] += 5000
        parent = await commands.jobs.get(job.job_id)
        pending = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind='transfer.execute'", (job.job_id,))
        if pending:
            break
    assert pending
    assert parent["state"] == "waiting_external", parent
    (transfer_id,) = parent["result"]["dependency_job_ids"]
    assert (await commands.jobs.get(transfer_id))["state"] == "queued"
    assert not [call for call in drive.calls if call[0] in {"mkdir", "receive", "move"}]

    drive.calls.clear()
    drive.free_bytes = free_before_write
    assert await runner.run_once()
    transfer = await commands.jobs.get(transfer_id)
    receipts = await commands.db.fetchall("SELECT state FROM mw_operation_receipts WHERE job_id=?", (transfer_id,))
    parent = await _finish_subscription(runner, commands.jobs, job.job_id, now)
    outbox = await commands.db.fetchall("SELECT kind FROM mw_outbox WHERE job_id=?", (job.job_id,))
    inventory = await commands.db.fetchall("SELECT file_id FROM mw_episode_files")
    writes = [call[0] for call in drive.calls if call[0] in {"mkdir", "receive", "move"}]
    assert drive.calls[0] == ("free_space", "binding")
    if error:
        assert writes == [] and receipts == [] and inventory == []
        assert [row["kind"] for row in outbox] == ["notify"]
        assert transfer["state"] == "failed" and transfer["error"]["code"] == error, transfer
        assert parent["state"] == "failed" and parent["error"]["code"] == error, parent
        drive.free_bytes = 1024
        retry = await commands.run(actor, item["subscription_id"], item["revision"], "capacity-restored")
        recovered = await _finish_subscription(runner, commands.jobs, retry.job_id, now)
        assert recovered["state"] == "succeeded", recovered
        assert [call[1] for call in drive.calls if call[0] == "receive"] == ["e01"]
    else:
        assert writes == ["mkdir", "receive", "move"]
        assert len(receipts) == 3 and {row["state"] for row in receipts} == {"confirmed"}
        assert [row["file_id"] for row in inventory] == ["received-e01"]
        assert {row["kind"] for row in outbox} == {"emby.refresh", "notify"}
        assert transfer["state"] == parent["state"] == "succeeded"


async def _confirm_acquired_movie(db, jobs, registry, runner, drive, analyses):
    from types import SimpleNamespace

    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.library.analyzer import Analyzer
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.library import LibraryStore

    async def search(media_type, title, year):
        return [{"id": 99, "title": "Film", "release_date": "2023-01-01"}]

    async def details(media_type, tmdb_id):
        return {"id": tmdb_id, "title": "Film", "release_date": "2023-01-01"}

    registry.register("library.scan", Scanner(LibraryStore(db, jobs), drive).handle)
    registry.register("library.analyze", Analyzer(analyses, MediaMatcher(SimpleNamespace(search=search, details=details))).handle)
    context = CommandContext("admin:test", "admin_api", "analysis", "trace", "native:test")
    scan = await jobs.create(
        JobCommand(
            "library.scan",
            "root",
            "organize-scan",
            {"binding_id": "binding", "root_id": "root", "recursive": True},
            2,
            "library:default",
            context,
        )
    )
    assert await runner.run_once()
    snapshot = (await jobs.get(scan.job_id))["result"]["snapshot_id"]
    analysis = await jobs.create(
        JobCommand(
            "library.analyze",
            snapshot,
            "organize-analysis",
            {"snapshot_id": snapshot, "mode": "tmdb"},
            2,
            "library:default",
            context,
        )
    )
    assert await runner.run_once()
    ref = (await jobs.get(analysis.job_id))["result"]["analysis_id"]
    original = await analyses.get(ref)
    match = next(item for item in (await analyses.list_files(ref))["items"] if item["file_id"] == "landed")
    async with db.transaction() as tx:
        await analyses.correct_in(
            tx,
            ref,
            original["revision"],
            {"match_ids": [match["match_id"]]},
            decision="manual",
            canonical={"media_type": "movie", "tmdb_id": 99, "title": "Film", "year": 2023},
            episode_map={match["match_id"]: []},
        )
    fixed = await analyses.get(ref)
    async with db.transaction() as tx:
        await analyses.confirm_in(tx, ref, fixed["revision"])
    return ref, fixed["revision"]
