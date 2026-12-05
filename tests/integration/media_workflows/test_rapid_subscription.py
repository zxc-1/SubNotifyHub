import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_media_jobs import router as job_routes
from application.usecases.media_workflows.jobs import JobCommands
from application.usecases.media_workflows.search import SearchUsecase
from application.usecases.media_workflows.subscription_pipeline import SubscriptionPipeline
from application.usecases.media_workflows.subscriptions import SubscriptionUsecase
from application.usecases.media_workflows.transfer_jobs import TransferCoordinator, record_inventory_file
from domain.media_workflows.library import CloudEntry, EpisodeKey
from domain.media_workflows.search import ResourceProvenance, SourceOutcome
from domain.media_workflows.states import TERMINAL_JOB_STATES
from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
from integrations.media_workflows.search_expansion import SearchShareExpander
from integrations.media_workflows.search_sources import BuiltinSearchSources
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.schedules import ScheduleStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.subscriptions.inventory import InventoryStore
from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing, RapidSharePage
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.integration.media_workflows.test_subscription_api import make_commands, operator
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture
from tests.unit.netdisk_rapid.test_python_runtime import Provider, Writer, build

strm_db = _fixture
pytestmark = pytest.mark.asyncio
_FILE = "Film.2023.2160p.mkv"
_SHARE = "https://www.123pan.com/s/synthetic"
_PASSWORD = "1234"


class MovieProvider(Provider):
    def __init__(self, *, sha1):
        super().__init__(sha1=sha1)
        self.listed = 0
        self.resolved = 0

    async def list_share(self, share, *, parent_ref, access_secret):
        assert access_secret.password == _PASSWORD
        self.listed += 1
        return RapidShareListing((RapidShareEntry(_FILE, self.content.size, False, "file-1"),), 1)

    async def iter_share_pages(self, share, *, parent_ref, access_secret):
        listing = await self.list_share(share, parent_ref=parent_ref, access_secret=access_secret)
        yield RapidSharePage(listing.entries, None, listing.total)

    async def resolve(self, task, credential, access_secret):
        assert access_secret.password == _PASSWORD
        self.resolved += 1
        return replace(await super().resolve(task, credential, access_secret), name=_FILE)


class MovieWriter(Writer):
    def __init__(self, drive, *, hit):
        super().__init__(hit=hit)
        self.drive = drive

    async def rapid(self, source, cid):
        result = await super().rapid(source, cid)
        if result.success:
            self.drive.add(CloudEntry("binding", result.target_file_id, cid, _FILE, False, result.size, result.sha1, None, None))
        return result


class Metadata:
    async def details(self, media_type, tmdb_id):
        assert (media_type, tmdb_id) == ("movie", 99)
        return {"id": tmdb_id, "title": "Film", "release_date": "2023-01-01"}


def _runner(commands, drive, secrets, rapid, *, external=None, transfer_port=None):
    db, jobs = commands.db, commands.jobs

    class Discovery:
        def __init__(self, normalizer):
            self.normalizer = normalizer

        async def discover(self, query, words, deadline):
            hit = await self.normalizer.normalize(_SHARE, "Film 2023", _PASSWORD, query, ResourceProvenance("crawler", words[0], None, None, 1, None))
            return SourceOutcome("crawler", "success", (hit,), 1, 1, False, None, None, {})

    async def adapters(config, normalizer):
        return {"crawler": Discovery(normalizer)}

    receipts = ReceiptStore(db, jobs)
    bridge = transfer_port or RapidTransferAdapter(rapid.facade, external or ExternalTaskStore(db), secrets, drive)
    transfer = TransferCoordinator(
        jobs,
        receipts,
        drive,
        secrets,
        StagingService(drive, jobs, receipts),
        receive_factory=Pan115ReceiveAdapter,
        rapid=bridge,
        capacity=commands.check_capacity,
    )
    search = SearchUsecase(
        ConfigStore(db),
        jobs,
        commands.requests,
        secrets,
        builtin_sources=BuiltinSearchSources(secrets),
        extra_source_factory=adapters,
        expand_share=SearchShareExpander(secrets, None, rapid.facade).expand,
        rapid_providers=("pan123",),
    )
    pipeline = SubscriptionPipeline(jobs, commands.store, InventoryStore(db), Metadata(), search, transfer, None, drive, OutboxStore(db))
    registry = JobRegistry()
    pipeline.register(registry)
    transfer.register(registry)
    return JobRunner(jobs, registry, worker_id="acceptance", lease_ms=120_000, heartbeat_ms=1000)


@asynccontextmanager
async def _running(strm_db, tmp_path, *, hit):
    commands = await make_commands(strm_db)
    db, secrets, _ = strm_db
    drive = FakeDrive()
    drive.add(CloudEntry("binding", "100", "0", "Movies", True, 0, None, None, None))
    commands.drive = drive
    await db.execute(
        "UPDATE mw_bindings SET principal_digest='principal:binding', credential_ref=? WHERE binding_id='binding'", (credential_ref("UID=synthetic"),)
    )
    now = [commands.jobs.clock()]
    commands.jobs.clock = lambda: now[0]
    provider, writer = MovieProvider(sha1=hit), MovieWriter(drive, hit=hit)
    rapid = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(tmp_path / "rapid.db"))
    try:
        yield (commands, provider, writer, rapid, now, _runner(commands, drive, secrets, rapid))
    finally:
        await rapid.shutdown()


async def _start(commands, *, enable=True, variant="default", notify=False):
    actor = operator()
    subscription = (
        await commands.create(
            actor,
            {
                "media_type": "movie",
                "tmdb_id": 99,
                "title": "Film",
                "variant": variant,
                "target": {"binding_id": "binding", "root_id": "100"},
                "policy": {
                    "search_sources": ["crawler"],
                    "enable_rapid": enable,
                    "pause_when_complete": False,
                    "quality": {"min_resolution": "2160p"},
                    "postprocess": {"notify": notify},
                },
            },
            f"create-{variant}",
        )
    )["subscription"]
    return await commands.run(actor, subscription["subscription_id"], subscription["revision"], f"run-{variant}")


async def _settle(runner, rapid, jobs, job_ids, now):
    for _ in range(30):
        worked = await runner.run_once()
        await rapid.worker.join()
        rows = [await jobs.get(job_id) for job_id in job_ids]
        if all(row["state"] in TERMINAL_JOB_STATES for row in rows):
            return rows
        if not worked:
            now[0] += 5_000
    pytest.fail(f"jobs did not settle: {rows}")


@asynccontextmanager
async def _job_client(commands):
    app = FastAPI()
    app.include_router(job_routes)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(
        require_ready=lambda: None, backend_instance_id="native:test", jobs=commands.jobs, job_commands=JobCommands(commands.jobs, commands.requests)
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


@asynccontextmanager
async def _pause_target_proof(runner, monkeypatch):
    reached, resume = asyncio.Event(), asyncio.Event()
    prove = RapidTransferAdapter._target_proof

    async def blocked(adapter, binding):
        result = await prove(adapter, binding)
        reached.set()
        await resume.wait()
        return result

    with monkeypatch.context() as pause:
        pause.setattr(RapidTransferAdapter, "_target_proof", blocked)
        work = asyncio.create_task(runner.run_once())
        try:
            await asyncio.wait_for(reached.wait(), timeout=3)
            yield
        finally:
            resume.set()
            await work


async def _cancel_during_target_proof(client, child_id, runner, monkeypatch):
    async with _pause_target_proof(runner, monkeypatch):
        url = f"/api/media/jobs/{child_id}"
        job = (await client.get(url)).json()["data"]
        assert job["effects"]["unknown_operations"] == 1
        cancelled = await client.post(f"{url}/cancel", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "cancel"})
        assert cancelled.status_code == 202, cancelled.text


@pytest.mark.parametrize("stop", ["cancel", "timeout"])
async def test_first_rapid_dispatch_stops_during_target_proof(strm_db, tmp_path, monkeypatch, stop):
    async with _running(strm_db, tmp_path, hit=True) as (commands, provider, writer, rapid, now, runner):
        parent = await _start(commands)
        child = await advance_job(runner, commands.jobs, parent.job_id, now=now, child_kind="transfer.execute")
        child_id = child["job_id"]
        if stop == "cancel":
            async with _job_client(commands) as client:
                await _cancel_during_target_proof(client, child_id, runner, monkeypatch)
        else:
            await commands.db.execute("UPDATE mw_job_attempts SET timeout_seconds=1 WHERE job_id=?", (child_id,))
            async with _pause_target_proof(runner, monkeypatch):
                now[0] += 1000
        (child,) = await _settle(runner, rapid, commands.jobs, [child_id], now)
        if stop == "cancel":
            assert child["state"] == "cancelled"
        else:
            assert child["state"] == "failed" and child["error"]["code"] == "TASK_TIMEOUT"
        assert provider.resolved == writer.rapids == writer.uploads == 0
        assert not await rapid.facade.list_tasks(limit=10)
        op = await commands.db.fetchone("SELECT operation_key,state FROM mw_operation_receipts WHERE job_id=?", (child_id,))
        assert op["state"] == "confirmed"
        assert (await rapid.facade.get_submission_by_key(f"media:{op['operation_key']}"))["state"] == "cancelled"


@pytest.mark.parametrize("cancel", [False, True])
async def test_subscription_accepts_the_original_transfer_port(strm_db, tmp_path, monkeypatch, cancel):
    async with _running(strm_db, tmp_path, hit=True) as (commands, provider, writer, rapid, now, _):
        _, secrets, _ = strm_db
        drive = commands.drive
        bridge = RapidTransferAdapter(rapid.facade, ExternalTaskStore(commands.db), secrets, drive)
        submitted = []

        class OriginalTransferPort:
            async def ensure_submitted(self, request):
                submitted.append(request.operation_key)
                return await bridge.ensure_submitted(request)

            async def reconcile(self, operation_key):
                return await bridge.reconcile(operation_key)

            async def request_cancel(self, operation_key):
                return await bridge.request_cancel(operation_key)

        runner = _runner(commands, drive, secrets, rapid, transfer_port=OriginalTransferPort())
        parent = await _start(commands)
        child = await advance_job(runner, commands.jobs, parent.job_id, now=now, child_kind="transfer.execute")
        child_id = child["job_id"]
        if cancel:
            mark_dispatched = ReceiptStore.mark_dispatched

            async def cancel_after_dispatch(store, claim, operation_key):
                await mark_dispatched(store, claim, operation_key)
                job = await commands.jobs.get(claim.job_id)
                async with _job_client(commands) as client:
                    response = await client.post(
                        f"/api/media/jobs/{claim.job_id}/cancel", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "cancel"}
                    )
                assert response.status_code == 202, response.text

            monkeypatch.setattr(ReceiptStore, "mark_dispatched", cancel_after_dispatch)
        job_ids = [child_id] if cancel else [child_id, parent.job_id]
        results = await _settle(runner, rapid, commands.jobs, job_ids, now)
        assert [row["state"] for row in results] == (["cancelled"] if cancel else ["succeeded", "succeeded"])
        assert len(submitted) == provider.resolved == writer.rapids == int(not cancel)


@pytest.mark.parametrize("mode", ["disabled", "hit", "miss"])
async def test_subscription_rapid_policy_controls_real_transfer_and_never_uploads(strm_db, tmp_path, mode):
    async with _running(strm_db, tmp_path, hit=mode != "miss") as (commands, provider, writer, rapid, now, runner):
        parent = await _start(commands, enable=mode != "disabled", notify=True)
        (result,) = await _settle(runner, rapid, commands.jobs, [parent.job_id], now)
        tasks = await rapid.facade.list_tasks(limit=10)
        inventory = await commands.db.fetchall("SELECT file_id FROM mw_episode_files")
        notice = await commands.db.fetchone(
            """SELECT json_extract(payload_json,'$.counts.saved_files'),json_extract(payload_json,'$.counts.saved_bytes'),
                      json_array_length(payload_json,'$.saved_episodes') FROM mw_outbox WHERE job_id=? AND kind='notify'""",
            (parent.job_id,),
        )
        if mode == "disabled":
            (candidate,) = result["result"]["search"]["candidates"]
            assert candidate["reason_code"] == "RAPID_DISABLED_BY_POLICY"
            assert tasks == () and inventory == []
            assert notice is None
            assert provider.listed == provider.resolved == writer.rapids == writer.uploads == 0
            return
        child = (await commands.jobs.list(kind="transfer.execute"))["items"][0]
        assert child["effects"] == {"verified_files": int(mode == "hit"), "committed_artifacts": 0, "unknown_operations": 0}
        assert (child["error"] or {}).get("code") == (None if mode == "hit" else "RAPID_MISS")
        (task_view,) = tasks
        task = await rapid.task_service.store.get_task(task_view.task_id)
        assert task.allow_ordinary_upload is False
        assert provider.resolved == writer.rapids == 1 and writer.uploads == 0
        if mode == "hit":
            assert tuple(notice) == (1, provider.content.size, 0)
            assert result["state"] == child["state"] == "succeeded"
            assert task_view.status == "success" and task_view.transfer_mode == "target_hash_rapid"
            assert [row["file_id"] for row in inventory] == ["123"]
        else:
            assert tuple(notice) == (0, 0, 0)
            assert result["state"] == child["state"] == "failed"
            assert task_view.status == "failed" and task_view.error_code == "RAPID_MISS"
            assert provider.content.downloads == 1 and task.upload_checkpoint_json is None and inventory == []
            assert (result["error"] or {}).get("code") == "RAPID_MISS"
            assert result["result"]["outcome"] != "no_update"


@pytest.mark.parametrize("inventory_resolution", ["1080p", "2160p"])
async def test_queued_rapid_rechecks_new_inventory_before_dispatch(strm_db, tmp_path, inventory_resolution):
    async with _running(strm_db, tmp_path, hit=True) as (commands, provider, writer, rapid, now, runner):
        parent = await _start(commands)
        child = await advance_job(runner, commands.jobs, parent.job_id, now=now, child_kind="transfer.execute")
        child_id = child["job_id"]
        assert (await commands.jobs.get(child_id))["state"] == "queued"

        competing_target = CloudEntry("binding", "124", "100", f"Film.2023.{inventory_resolution}.mkv", False, 100, "a" * 40, None, None)
        commands.drive.add(competing_target)
        async with commands.db.transaction() as tx:
            await record_inventory_file(tx, competing_target, (EpisodeKey("movie", 99, -1, -1),), now[0])

        parent_outcome, child_outcome = await _settle(runner, rapid, commands.jobs, [parent.job_id, child_id], now)
        assert parent_outcome["state"] == child_outcome["state"] == "succeeded"
        receipts = await commands.db.fetchall("SELECT state FROM mw_operation_receipts WHERE job_id=?", (child_id,))
        targets = await commands.db.fetchall("SELECT file_id FROM mw_episode_files ORDER BY file_id")
        if inventory_resolution == "2160p":
            assert writer.rapids == writer.uploads == provider.resolved == 0
            assert receipts == []
            assert [row["file_id"] for row in targets] == ["124"]
        else:
            assert writer.rapids == provider.resolved == 1 and writer.uploads == 0
            assert [row["state"] for row in receipts] == ["confirmed"]
            assert [row["file_id"] for row in targets] == ["123", "124"]


class _InterruptedMediaBackfill(ExternalTaskStore):
    async def observe(self, *args, **kwargs):
        raise RuntimeError("interrupted after Rapid reservation, before media backfill")


async def _reservation_left_by(rapid, key, window):
    """Rapid's durable submission after the interruption window: none, reserved without a task, or already written."""
    rapid_row = await rapid.facade.get_submission_by_key(f"media:{key}")
    if window == "before_reserve":
        assert rapid_row is None
    elif window == "after_reserve":
        assert rapid_row["state"] == "reserved"
        assert not await rapid.facade.list_tasks(limit=10)
    else:
        assert rapid_row["task_status"] == "success"
    return rapid_row


def _reopened_commands(reopened, media_path, drive, now):
    vault = MediaSecretVault.open(media_path)
    secrets = SecretsStore(reopened, vault)
    jobs = JobStore(reopened, clock=lambda: now[0])
    commands = SubscriptionUsecase(
        reopened,
        SubscriptionStore(reopened),
        jobs,
        IdempotencyStore(reopened, vault),
        ScheduleStore(reopened),
        secrets,
        drive,
        outbox=OutboxStore(reopened),
        job_available=lambda _kind: True,
        source_available=lambda _source: True,
    )
    return commands, jobs, secrets


async def _assert_cancelled_without_writes(reopened, restarted, provider, writer, media_receipt, resumed, rapid_row, external):
    assert media_receipt["receipt"]["state"] == resumed["state"] == "cancelled"
    if rapid_row:
        assert resumed["task_id"] == rapid_row["task_id"]
    assert external is None and not await restarted.facade.list_tasks(limit=10)
    assert provider.resolved == writer.rapids == writer.uploads == 0
    assert not await reopened.fetchall("SELECT file_id FROM mw_episode_files")


@pytest.mark.parametrize(
    ("window", "cancel"),
    [
        ("before_reserve", None),
        ("after_reserve", None),
        ("after_write", None),
        ("before_reserve", "early"),
        ("after_reserve", "early"),
        ("before_reserve", "during_proof"),
        ("after_reserve", "during_proof"),
    ],
)
async def test_same_media_subscription_joins_dispatched_rapid_across_both_database_reopens(strm_db, tmp_path, monkeypatch, window, cancel):
    _, secrets, media_path = strm_db
    async with _running(strm_db, tmp_path, hit=True) as (commands, provider, writer, rapid, now, _runner_before):
        first = await _start(commands, variant="first")
        drive, db = commands.drive, commands.db
        runner = _runner(commands, drive, secrets, rapid, external=_InterruptedMediaBackfill(db) if window == "after_write" else None)
        child = await advance_job(runner, commands.jobs, first.job_id, now=now, child_kind="transfer.execute")
        child_id = child["job_id"]
        reserve = rapid.task_service.store.reserve_submission

        async def interrupted_reservation(*args):
            if window == "after_reserve":
                await reserve(*args)
            raise RuntimeError("interrupted before the Rapid task was created")

        with monkeypatch.context() as interruption:
            if window != "after_write":
                interruption.setattr(rapid.task_service.store, "reserve_submission", interrupted_reservation)
            assert await runner.run_once()
        await rapid.worker.join()
        in_flight = await commands.jobs.get(child_id)
        assert in_flight["state"] == "reconciling", in_flight
        operation = await db.fetchone("SELECT operation_key,state FROM mw_operation_receipts WHERE job_id=?", (child_id,))
        assert operation["state"] == "dispatched"
        key = operation["operation_key"]
        assert await ExternalTaskStore(db).get(key) is None
        assert writer.rapids == int(window == "after_write")
        rapid_row = await _reservation_left_by(rapid, key, window)

        if not cancel:
            # Keep the first remote write unresolved while the second subscription scans.
            await db.execute("UPDATE mw_jobs SET available_at_ms=? WHERE job_id=?", (now[0] + 60000, child_id))
            second = await _start(commands, variant="second")
            await advance_job(runner, commands.jobs, second.job_id, now=now, child_kind="transfer.execute")
            waiting = await commands.jobs.get(second.job_id)
            assert waiting["state"] == "waiting_external", waiting
            assert waiting["result"]["dependency_job_ids"] == [child_id]
        assert len((await commands.jobs.list(kind="transfer.execute"))["items"]) == 1

    reopened = await Db.open(media_path)
    restarted = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(tmp_path / "rapid.db"))
    try:
        await reopened.execute("UPDATE mw_jobs SET available_at_ms=? WHERE job_id=?", (now[0], child_id))

        async def forbidden_submission(**kwargs):
            pytest.fail("a previously dispatched Rapid operation must be reconciled by its durable key")

        if window == "after_write":
            monkeypatch.setattr(restarted.facade, "submit_native_entry_idempotent", forbidden_submission)
        commands, jobs, secrets = _reopened_commands(reopened, media_path, drive, now)
        runner = _runner(commands, drive, secrets, restarted)
        async with _job_client(commands) as client:
            url = f"/api/media/jobs/{child_id}"
            pending = await client.get(url)
            assert pending.status_code == 200
            assert pending.json()["data"]["effects"]["unknown_operations"] == 1
            if cancel == "early":
                cancelled = await client.post(
                    f"{url}/cancel", json={"expected_revision": pending.json()["data"]["revision"]}, headers={"Idempotency-Key": "cancel"}
                )
                assert cancelled.status_code == 202, cancelled.text
            elif cancel == "during_proof":
                await _cancel_during_target_proof(client, child_id, runner, monkeypatch)
            job_ids = [child_id] if cancel else [first.job_id, second.job_id, child_id]
            results = await _settle(runner, restarted, jobs, job_ids, now)
            settled = await client.get(url)
            assert settled.status_code == 200 and settled.json()["data"]["effects"]["unknown_operations"] == 0
            assert settled.json()["data"]["state"] == ("cancelled" if cancel else "succeeded")
        media_receipt = await ReceiptStore(reopened, jobs).get(key)
        external = await ExternalTaskStore(reopened).get(key)
        resumed = await restarted.facade.get_submission_by_key(f"media:{key}")
        assert media_receipt["state"] == "confirmed"
        if cancel:
            await _assert_cancelled_without_writes(reopened, restarted, provider, writer, media_receipt, resumed, rapid_row, external)
            return
        assert [row["state"] for row in results] == ["succeeded"] * 3
        assert resumed["state"] == "ready" and resumed["task_status"] == "success"
        assert external["external_task_id"] == resumed["task_id"] and external["state"] == "verified"
        if rapid_row:
            assert resumed["task_id"] == rapid_row["task_id"]
        assert len(await restarted.facade.list_tasks(limit=10)) == 1 and provider.resolved == writer.rapids == 1 and writer.uploads == 0
        assert [row["file_id"] for row in await reopened.fetchall("SELECT file_id FROM mw_episode_files")] == ["123"]
    finally:
        await restarted.shutdown()
        await reopened.close()
