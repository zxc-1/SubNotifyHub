from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace

import pytest

from application.usecases.media_workflows.transfer_jobs import TransferCoordinator, record_inventory_file
from domain.media_workflows.acquisition import SourceCandidate, TransferRequest
from domain.media_workflows.library import CloudEntry, DirectoryPage, EpisodeKey, MediaEvidence
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


class ReceivingDrive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.add(CloudEntry("binding", "root", "0", "Root", True, 0, None, None, None))
        self.name = "Film.mkv"
        self.receives = 0
        self.moves = 0
        self.digest = hashlib.sha1(b"movie").hexdigest()

    async def mkdir(self, binding_id, parent_id, name, operation_key):
        made = CloudEntry(binding_id, "stage", parent_id, name, True, 0, None, None, None)
        self.add(made)
        return made

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        self.receives += 1
        self.add(CloudEntry(binding_id, "landed", parent_id, self.name, False, 5, self.digest, None, None))

    async def move(self, binding_id, file_id, parent_id, operation_key):
        self.moves += 1
        self.add(replace(self.entries[(binding_id, file_id)], parent_id=parent_id))
        raise OSError("provider accepted the move before response loss")


@pytest.mark.asyncio
async def test_receive_and_move_once_across_interrupted_terminal_commit(strm_db, monkeypatch):
    db, secrets, _ = strm_db
    jobs = JobStore(db)
    drive = ReceivingDrive()
    receipts = ReceiptStore(db, jobs)
    coordinator = TransferCoordinator(jobs, receipts, drive, secrets, StagingService(drive, jobs, receipts), receive_factory=Pan115ReceiveAdapter)
    context = CommandContext("admin:test", "admin_api", "one", "trace", "native:test")
    parent = await jobs.create(JobCommand("subscription.run", "sub", "parent", {}, 1, "library:default", context))
    claim = await jobs.claim("parent", jobs.clock(), 60_000)
    assert claim.job_id == parent.job_id
    secret = await secrets.put(
        {"share_code": "synthetic", "receive_code": None}, purpose="share_access", owner_ref="library:default", created_at_ms=jobs.clock()
    )
    candidate = SourceCandidate(
        "file",
        "pan115",
        {"file_id": "share-file", "name": "Film.mkv"},
        secret,
        MediaEvidence("Film", 2023, (EpisodeKey("movie", 99, -1, -1),), {}, 1, ()),
        5,
        drive.digest,
        (),
    )
    request = TransferRequest("op", candidate, "binding", "root", "library:default")
    children = await coordinator.submit(claim, (request,))
    assert await coordinator.submit(claim, (request,)) == children
    original = coordinator._record_verified

    async def interrupt(*args, **kwargs):
        monkeypatch.setattr(coordinator, "_record_verified", original)
        raise RuntimeError("interrupted after provider receipt")

    monkeypatch.setattr(coordinator, "_record_verified", interrupt)
    registry = JobRegistry()
    coordinator.register(registry)
    runner = JobRunner(jobs, registry, worker_id="child", lease_ms=60_000, heartbeat_ms=1000)
    assert await runner.run_once()
    view = await jobs.get(children[0])
    assert view["state"] == "failed"
    await jobs.retry(children[0], view["revision"])
    assert await runner.run_once()
    result = await jobs.get(children[0])
    assert result["state"] == "succeeded" and result["result"]["target"]["parent_id"] == "root"
    assert drive.moves == 1 and drive.receives == 1


def _transfer_worker(db, secrets, drive, *, worker, clock=None):
    jobs = JobStore(db) if clock is None else JobStore(db, clock=clock)
    receipts = ReceiptStore(db, jobs)
    transfers = TransferCoordinator(jobs, receipts, drive, secrets, StagingService(drive, jobs, receipts), receive_factory=Pan115ReceiveAdapter)
    registry = JobRegistry()
    transfers.register(registry)
    return transfers, JobRunner(jobs, registry, worker_id=worker, lease_ms=60_000, heartbeat_ms=1000)


async def _parent_claim(jobs, key, episode, min_resolution):
    subscription = {
        "target": {"binding_id": "binding", "root_id": "root"},
        "media_type": "tv",
        "tmdb_id": 99,
        "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": episode, "max_episode": episode}}},
        "policy": {"quality": {"min_resolution": min_resolution}},
    }
    context = CommandContext("admin:test", "admin_api", key, "trace-" + key, "native:test")
    receipt = await jobs.create(JobCommand("subscription.run", key, key, {"subscription": subscription}, 1, "library:default", context))
    claim = await jobs.claim(key, jobs.clock(), 60_000)
    assert claim.job_id == receipt.job_id
    return claim


def _request(drive, secret, source, episode):
    file = drive.sources[source]
    candidate = SourceCandidate(
        source,
        "pan115",
        {"file_id": source, "name": file.name},
        secret,
        MediaEvidence("Show", 2024, (EpisodeKey("tv", 99, 1, episode),), {}, 1, ()),
        file.size,
        file.sha1,
        (),
    )
    return TransferRequest("receive-" + source, candidate, "binding", "root", "library:default")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("second_episode", "second_minimum", "reuse"),
    [(1, "1080p", True), (1, "2160p", False), (2, "1080p", False)],
    ids=["satisfied", "quality-gap", "episode-gap"],
)
async def test_delayed_115_transfer_rechecks_competing_subscription_inventory_after_restart(strm_db, monkeypatch, second_episode, second_minimum, reuse):
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, path = strm_db
    drive = SubscriptionDrive({"first": ("Show.S01E01.1080p.First.mkv", (1,)), "second": (f"Show.S01E{second_episode:02}.2160p.Second.mkv", (second_episode,))})
    transfers, runner = _transfer_worker(db, secrets, drive, worker="before-restart")
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=transfers.jobs.clock())
    first = await _parent_claim(transfers.jobs, "subscription-one", 1, "1080p")
    second = await _parent_claim(transfers.jobs, "subscription-two", second_episode, second_minimum)
    second_request = _request(drive, secret, "second", second_episode)
    attached = await transfers.submit(first, (_request(drive, secret, "first", 1),))
    started, release = asyncio.Event(), asyncio.Event()
    receive = drive.receive_share_file

    async def in_flight(*args):
        started.set()
        await release.wait()
        await receive(*args)

    with monkeypatch.context() as active:
        active.setattr(drive, "receive_share_file", in_flight)
        async with asyncio.timeout(5), asyncio.TaskGroup() as workers:
            first_worker = workers.create_task(runner.run_once())
            await started.wait()
            assert await transfers.submit(second, (second_request,)) == attached
            release.set()
        assert first_worker.result()
    assert (await transfers.jobs.get(attached[0]))["state"] == "succeeded"

    await db.close()
    restarted = await Db.open(path)
    try:
        transfers, runner = _transfer_worker(restarted, SecretsStore(restarted, MediaSecretVault.open(path)), drive, worker="after-restart")
        (child,) = await transfers.submit(second, (second_request,))
        assert child != attached[0]
        assert await runner.run_once()
        job = await transfers.jobs.get(child)
        assert job["state"] == "succeeded", job
        assert job["effects"]["verified_files"] == 1
        assert [call[1] for call in drive.calls if call[0] == "receive"] == (["first"] if reuse else ["first", "second"])
        if reuse:
            assert job["result"]["outcome"] == "already_verified"
            assert await transfers.receipts.get(second_request.operation_key + ":stage") is None
        else:
            assert job["result"]["target"]["file_id"] == drive.sources["second"].file_id
    finally:
        await restarted.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["confirmed-stage", "unknown-stage", "unknown-receive"])
async def test_competing_inventory_preserves_existing_115_operation_evidence(strm_db, monkeypatch, phase):
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    db, secrets, path = strm_db
    now = 10_000
    drive = SubscriptionDrive({"ours": ("Show.S01E01.2160p.mkv", (1,))})
    transfers, runner = _transfer_worker(db, secrets, drive, worker="first", clock=lambda: now)
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=now)
    parent = await _parent_claim(transfers.jobs, "ours", 1, "1080p")
    request = _request(drive, secret, "ours", 1)
    (child,) = await transfers.submit(parent, (request,))
    stage_key = request.operation_key + ":stage"
    if phase == "confirmed-stage":
        claim = await transfers.jobs.claim("interrupted", now, 60_000)
        await transfers.staging.ensure(claim, stage_key, "binding", "root")
        await transfers.jobs.release_after_stop(claim)
    else:
        if phase == "unknown-stage":
            mkdir = drive.mkdir

            async def delayed_mkdir(binding_id, parent_id, name, operation_key):
                entry = await mkdir(binding_id, parent_id, name, operation_key)
                drive.pages[binding_id, parent_id, None] = DirectoryPage((), None, True)
                return entry

            monkeypatch.setattr(drive, "mkdir", delayed_mkdir)
            pending_key = stage_key
        else:
            receive = drive.receive_share_file

            async def delayed_receive(binding_id, share_code, receive_code, source_file_id, parent_id):
                await receive(binding_id, share_code, receive_code, source_file_id, parent_id)
                drive.pages[binding_id, parent_id, None] = DirectoryPage((), None, True)

            monkeypatch.setattr(drive, "receive_share_file", delayed_receive)
            pending_key = request.operation_key
        assert await runner.run_once()
        assert (await transfers.receipts.get(pending_key))["state"] == "unknown"

    competitor = replace(drive.sources["ours"], file_id="other", parent_id="root", name="Show.S01E01.1080p.Other.mkv")
    drive.add(competitor)
    async with db.transaction() as tx:
        await record_inventory_file(tx, competitor, request.candidate.evidence.episodes, now)

    await db.close()
    restarted = await Db.open(path)
    try:
        transfers, runner = _transfer_worker(restarted, SecretsStore(restarted, MediaSecretVault.open(path)), drive, worker="second", clock=lambda: now)
        if phase != "confirmed-stage":
            now += 5000
            assert await runner.run_once()
            assert (await transfers.jobs.get(child))["state"] == "reconciling"
            assert (await transfers.receipts.get(pending_key))["state"] == "unknown"
            drive.pages.clear()
            now += 5000
            assert await runner.run_once()
            assert (await transfers.receipts.get(pending_key))["state"] == "confirmed"

        stage = await transfers.receipts.get(stage_key)
        assert stage["state"] == "confirmed"
        previous_calls = len(drive.calls)
        assert await runner.run_once()
        final = await transfers.jobs.get(child)
        assert final["state"] == "succeeded", final
        assert ("stat", "binding", stage["receipt"]["file_id"]) in drive.calls[previous_calls:]
        assert sum(call[0] == "mkdir" for call in drive.calls) == 1
        assert [call[1] for call in drive.calls if call[0] == "receive"] == (["ours"] if phase == "unknown-receive" else [])
        if phase == "unknown-receive":
            assert final["result"]["target"]["file_id"] == drive.sources["ours"].file_id
            assert (await transfers.receipts.get(request.operation_key + ":promote"))["state"] == "confirmed"
        else:
            assert final["result"]["outcome"] == "already_verified"
            assert await transfers.receipts.get(request.operation_key) is None
    finally:
        await restarted.close()


async def _series_claim(jobs, key, episodes):
    subscription = {
        "target": {"binding_id": "binding", "root_id": "root"},
        "media_type": "tv",
        "tmdb_id": 99,
        "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": min(episodes), "max_episode": max(episodes)}}},
        "policy": {"quality": {"min_resolution": "1080p"}},
    }
    context = CommandContext("admin:test", "admin_api", key, "trace-" + key, "native:test")
    receipt = await jobs.create(JobCommand("subscription.run", key, key, {"subscription": subscription}, 1, "library:default", context))
    claim = await jobs.claim(key, jobs.clock(), 60_000)
    assert claim.job_id == receipt.job_id
    return claim


@pytest.mark.asyncio
async def test_an_unknown_promotion_holds_back_only_transfers_into_the_same_name(strm_db):
    from tests.integration.media_workflows.test_subscription_pipeline import SubscriptionDrive

    class LostPromotion(SubscriptionDrive):
        async def move(self, binding_id, file_id, parent_id, operation_key):
            if file_id == "received-first":
                self.calls.append(("move", binding_id, file_id, parent_id, operation_key))
                raise OSError("the move timed out before the provider answered")
            return await super().move(binding_id, file_id, parent_id, operation_key)

    db, secrets, _ = strm_db
    now = 10_000
    sources = {"first": ("Show.S01E01.1080p.mkv", (1,)), "second": ("Show.S01E02.1080p.mkv", (2,)), "same-name": ("show.s01e01.1080p.MKV", (3,))}
    drive = LostPromotion(sources)
    transfers, runner = _transfer_worker(db, secrets, drive, worker="worker", clock=lambda: now)
    secret = await secrets.put({"share_code": "synthetic"}, purpose="share_access", owner_ref="library:default", created_at_ms=now)
    parent = await _series_claim(transfers.jobs, "subscription", (1, 2, 3))
    (first,) = await transfers.submit(parent, (_request(drive, secret, "first", 1),))
    assert await runner.run_once()
    assert (await transfers.jobs.get(first))["state"] == "reconciling"
    assert (await transfers.receipts.get("receive-first:promote"))["state"] == "unknown"

    (second,) = await transfers.submit(parent, (_request(drive, secret, "second", 2),))
    (same_name,) = await transfers.submit(parent, (_request(drive, secret, "same-name", 3),))
    assert await runner.run_once()
    assert await runner.run_once()
    assert (await transfers.jobs.get(second))["state"] == "succeeded"
    held = await transfers.jobs.get(same_name)
    assert (held["state"], held["error"]["code"]) == ("waiting_retry", "CLOUD_PATH_BUSY")
    assert (await transfers.receipts.get("receive-same-name:promote")) is None
    assert [call[2] for call in drive.calls if call[0] == "move"] == ["received-first", "received-second"]
