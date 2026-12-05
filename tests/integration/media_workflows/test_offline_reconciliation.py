import asyncio

import pytest

from domain.media_workflows.acquisition import CloudDownloadRequest, MagnetCandidate
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, CommandContext, JobCommand, MediaEvidence
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.library.staging import StagingService
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore
from tests.media_workflows_fake_drive import FakeDrive

_HASH = "a" * 40
_CONTEXT = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
_ED2K_DIGEST = "abcdef0123456789" * 2
_ED2K_TASK = {"url": f"ed2k://|file|Fixture.mp4|312387|{_ED2K_DIGEST.upper()}|/", "info_hash": _ED2K_DIGEST, "status": 2}


class OfflineDrive(FakeDrive):
    def __init__(self, *, include_ed2k=False):
        super().__init__()
        self.submitted = []
        self.status = None
        self.percent_done = None
        self.pages_seen = []
        self.include_ed2k = include_ed2k

    async def offline_submit(self, binding_id, magnet, parent_id):
        self.submitted.append((binding_id, parent_id))
        assert "fake-tracker-passkey" in magnet and parent_id != "0"
        raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "submission reply lost")

    async def offline_page(self, binding_id, page):
        self.pages_seen.append(page)
        entries = [{"info_hash": "b" * 40, "status": 2, "wp_path_id": "0"}] if page == 1 else []
        if page == 2 and self.status is not None:
            entries = [{"info_hash": _HASH, "status": self.status, "stat": 12, "wp_path_id": self.submitted[0][1]}]
            if self.percent_done is not None:
                entries[0]["percentDone"] = self.percent_done
        if page == 1 and self.include_ed2k:
            entries.insert(0, _ED2K_TASK.copy())
        return {"page": page, "page_count": 2, "tasks": entries}


def _build(db, drive, vault, clock):
    from application.usecases.media_workflows.offline_jobs import OfflineJobs
    from integrations.media_workflows.pan115_offline import Pan115OfflineAdapter

    jobs = JobStore(db, clock=clock)
    receipts, secrets = ReceiptStore(db, jobs), SecretsStore(db, vault)
    external = ExternalTaskStore(db)
    return jobs, OfflineJobs(drive, jobs, receipts, secrets, external, StagingService(drive, jobs, receipts), adapter_factory=Pan115OfflineAdapter)


def _runner(jobs, offline):
    registry = JobRegistry()
    registry.register("acquisition.offline", offline.handle, control=offline.control)
    return JobRunner(jobs, registry, worker_id="offline", lease_ms=5000, heartbeat_ms=100)


async def _seed_acquisition(db, jobs, offline, *, config_revision=1):
    from services.media_workflows.acquisition.operations import offline_operation_key

    await db.execute(
        "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES ('binding','pan115','p','env','verified',0)"
    )
    key = offline_operation_key("binding", _HASH)
    secret = await offline.secrets.put(
        {"magnet": f"magnet:?xt=urn:btih:{_HASH}&tr=https://tracker.invalid/fake-tracker-passkey"},
        purpose="share_access",
        owner_ref="library:default",
        created_at_ms=jobs.clock(),
    )
    args = {
        "operation_key": key,
        "binding_id": "binding",
        "staging_parent_id": "0",
        "infohash": _HASH,
        "candidate_id": "test-magnet",
        "magnet_secret_ref": secret,
        "evidence": {"title": "Film", "year": 2025, "episodes": [], "quality": {}, "confidence": 0.99, "reasons": []},
    }
    job = await jobs.create(JobCommand("acquisition.offline", "binding:test", key, args, config_revision, "library:default", _CONTEXT))
    return key, job.job_id


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ("preflight", "submit", "poll"))
async def test_offline_persists_provider_retry_deadline_across_reopen(tmp_path, phase):
    now, retry_at = 1000, 901_000

    def throttled():
        return MediaWorkflowError("PROVIDER_RATE_LIMITED", "fixture rate limit", details={"retry_at_ms": retry_at})

    class RateLimitedDrive(OfflineDrive):
        async def offline_page(self, binding_id, page):
            result = await super().offline_page(binding_id, page)
            if page == 2 and now < retry_at and (phase == "preflight" or phase == "poll" and self.submitted):
                raise throttled()
            return result

        async def offline_submit(self, binding_id, magnet, parent_id):
            self.submitted.append((binding_id, parent_id))
            if phase == "submit":
                raise throttled()

    drive = RateLimitedDrive()
    path = tmp_path / "offline-rate-limit.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: now)
        key, job_id = await _seed_acquisition(db, jobs, offline)
        runner = _runner(jobs, offline)
        assert await runner.run_once(now)
        if phase == "poll":
            now += 30_000
            assert await runner.run_once(now)
        job = await jobs.get(job_id)
        assert (job["state"], job["available_at_ms"], job["error"]["code"]) == ("waiting_external", retry_at, "PROVIDER_RATE_LIMITED"), job
        tracking = await offline.external.get(key)
        assert tracking["receipt"]["next_check_ms"] == retry_at
        operation = await offline.receipts.get(key)
        assert operation["state"] == {"preflight": "prepared", "submit": "unknown", "poll": "dispatched"}[phase]
        assert len(drive.submitted) == (phase != "preflight")
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, MediaSecretVault.open(path), lambda: now)
        runner = _runner(jobs, offline)
        checked = list(drive.pages_seen)
        now = retry_at - 1
        assert not await runner.run_once(now)
        assert drive.pages_seen == checked
        if phase == "submit":
            job = await jobs.get(job_id)
            await jobs.cancel(job_id, job["revision"])
            assert await runner.run_once(now)
            job = await jobs.get(job_id)
            assert (job["state"], job["available_at_ms"]) == ("cancel_requested", retry_at)
            assert drive.pages_seen == checked

        now = retry_at
        assert await runner.run_once(now)
        if phase == "preflight":
            assert await runner.run_once(now)
        assert len(drive.submitted) == 1
        assert drive.pages_seen[len(checked) :] == [1, 2]
        stage = drive.submitted[0][1]
        drive.add(CloudEntry("binding", "222", stage, "Film.2025.mkv", False, 100, "other-sha1", None, None))
        drive.status = 2
        now = (await jobs.get(job_id))["available_at_ms"]
        assert await runner.run_once(now)
        if phase == "submit":
            assert (await jobs.get(job_id))["state"] == "cancelled"
        else:
            assert await runner.run_once(now)
            assert (await jobs.get(job_id))["state"] == "succeeded"
        assert (await offline.receipts.get(key))["state"] == "confirmed"
        assert len(drive.submitted) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_offline_uses_frozen_polling_intervals_and_review_timeout_after_reopen(tmp_path):
    path = tmp_path / "offline-configured-polling.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = OfflineDrive()
    now = 1000
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: now)
        async with db.transaction() as tx:
            config = await ConfigStore(db).update_in(tx, 1, {"offline": {"poll_seconds": 2, "max_poll_seconds": 7, "review_after_seconds": 18}}, "admin:test")
        key, job_id = await _seed_acquisition(db, jobs, offline, config_revision=config["revision"])
        assert await _runner(jobs, offline).run_once(now)
        job = await jobs.get(job_id)
        assert (job["state"], job["available_at_ms"]) == ("waiting_external", 3000)
        assert (await offline.external.get(key))["receipt"]["next_check_ms"] == 3000
        async with db.transaction() as tx:
            await ConfigStore(db).update_in(
                tx, config["revision"], {"offline": {"poll_seconds": 11, "max_poll_seconds": 99, "review_after_seconds": 3600}}, "admin:test"
            )
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, MediaSecretVault.open(path), lambda: now)
        runner = _runner(jobs, offline)
        now = 2999
        assert not await runner.run_once(now)
        drive.status = 1
        for due, next_check in ((3000, 7000), (7000, 14_000), (14_000, 21_000)):
            now = due
            assert await runner.run_once(now)
            job = await jobs.get(job_id)
            marker = (await offline.external.get(key))["receipt"]
            assert (job["state"], job["available_at_ms"], marker["next_check_ms"]) == ("waiting_external", next_check, next_check)
            assert marker["last_progress_at_ms"] == 3000

        now = 21_000
        assert await runner.run_once(now)
        job = await jobs.get(job_id)
        assert (job["state"], job["error"]["code"]) == ("waiting_review", "OFFLINE_POLL_EXPIRED")
        assert len(drive.submitted) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_recent_remote_progress_resets_offline_review_window(tmp_path):
    path = tmp_path / "offline-progress.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = OfflineDrive()
    now, day = 1000, 86_400_000
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: now)
        key, job_id = await _seed_acquisition(db, jobs, offline)
        runner = _runner(jobs, offline)
        assert await runner.run_once(now)
        now += 30_000
        drive.status = 0
        assert await runner.run_once(now)

        progress_at = now = day - 1000
        drive.status = 1
        assert await runner.run_once(now)
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, MediaSecretVault.open(path), lambda: now)
        runner = _runner(jobs, offline)
        now = day + 300_000
        assert await runner.run_once(now)
        assert (await jobs.get(job_id))["state"] == "waiting_external"
        assert (await offline.external.get(key))["receipt"]["last_progress_at_ms"] == progress_at

        now = progress_at + day
        assert await runner.run_once(now)
        job = await jobs.get(job_id)
        assert (job["state"], job["error"]["code"]) == ("waiting_review", "OFFLINE_POLL_EXPIRED")
        assert len(drive.submitted) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_running_download_extends_review_only_on_increasing_percentage(tmp_path):
    path = tmp_path / "offline-percentage.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = OfflineDrive()
    now, day = 1000, 86_400_000
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: now)
        key, job_id = await _seed_acquisition(db, jobs, offline)
        runner = _runner(jobs, offline)
        assert await runner.run_once(now)
        now += 30_000
        drive.status, drive.percent_done = 1, 12
        assert await runner.run_once(now)
        now += day
        drive.percent_done = "12.5"
        assert await runner.run_once(now)
        assert (await jobs.get(job_id))["state"] == "waiting_external"
        progress_at = now
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, MediaSecretVault.open(path), lambda: now)
        runner = _runner(jobs, offline)
        for percent in (None, "NaN", "Infinity", 101, -1, 2, "12.5"):
            now += 300_000
            drive.percent_done = percent
            assert await runner.run_once(now)
            assert (await offline.external.get(key))["receipt"]["last_progress_at_ms"] == progress_at
        now = progress_at + day
        assert await runner.run_once(now)
        job = await jobs.get(job_id)
        assert (job["state"], job["error"]["code"]) == ("waiting_review", "OFFLINE_POLL_EXPIRED")
        assert len(drive.submitted) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("include_ed2k", (False, True))
async def test_offline_reuses_waiting_job_and_reconciles_page_two_after_reopen(tmp_path, include_ed2k):
    from services.media_workflows.acquisition.operations import offline_operation_key

    path = tmp_path / "offline.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = OfflineDrive(include_ed2k=include_ed2k)
    now = 1000
    db = await Db.open(path)
    try:
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','env','verified',0)"
        )
        jobs, offline = _build(db, drive, vault, lambda: now)
        secrets = SecretsStore(db, vault)
        magnet = f"magnet:?xt=urn:btih:{_HASH}&tr=https%3A%2F%2Ftracker.invalid%2Ffake-tracker-passkey"
        secret = await secrets.put({"magnet": magnet}, purpose="share_access", owner_ref="library:default", created_at_ms=now)
        subscription = {"policy": {"space_guard": {"enabled": True, "min_free_bytes": 1}}, "target": {"binding_id": "binding", "root_id": "0"}}
        for label in ("sub-one", "sub-two"):
            await jobs.create(JobCommand("subscription.run", label, label, {"subscription": subscription}, 1, "library:default", _CONTEXT))
        left = await jobs.claim("one", now, 5000)
        right = await jobs.claim("two", now, 5000)
        request = CloudDownloadRequest(
            offline_operation_key("binding", _HASH),
            MagnetCandidate("candidate", _HASH, secret, MediaEvidence("Film", 2025, (), {}, 0.99, ()), ()),
            "binding",
            "0",
            "library:default",
        )
        job_id, same = await asyncio.gather(offline.submit_or_attach(left, request), offline.submit_or_attach(right, request))
        assert job_id == same
        assert (await jobs.get(job_id))["parent_job_id"] is None
        await jobs.finish(left, "succeeded", {})
        await jobs.finish(right, "cancelled", {})
        registry = JobRegistry()
        registry.register("acquisition.offline", offline.handle, control=offline.control)
        runner = JobRunner(jobs, registry, worker_id="offline", lease_ms=5000, heartbeat_ms=100)
        assert await runner.run_once(now)
        assert (await jobs.get(job_id))["state"] == "waiting_external"
        assert len(drive.submitted) == 1
    finally:
        await db.close()

    parent_id = drive.submitted[0][1]
    drive.add(CloudEntry("binding", "222", parent_id, "Film.2025.mkv", False, 100, "other-sha1", None, None))
    drive.add(CloudEntry("binding", "223", parent_id, "Different.2024.mkv", False, 200, "other-sha1", None, None))
    drive.status = 2
    drive.free_bytes = OSError("disk space cannot be read during reconciliation")
    now += 30_000
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: now)
        registry = JobRegistry()
        registry.register("acquisition.offline", offline.handle, control=offline.control)
        runner = JobRunner(jobs, registry, worker_id="resume", lease_ms=5000, heartbeat_ms=100)
        assert await runner.run_once(now)
        reconciled = await jobs.get(job_id)
        assert reconciled["state"] == "queued"
        assert reconciled["effects"] == {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
        assert await runner.run_once(now)
        result = await jobs.get(job_id)
        assert result["state"] == "succeeded", result
        assert result["result"]["output_complete"] is True
        assert result["effects"] == reconciled["effects"]
        assert [target["file_id"] for target in result["result"]["targets"]] == ["222"]
        assert drive.pages_seen[-2:] == [1, 2]
        assert len(drive.submitted) == 1
        assert drive.calls.count(("free_space", "binding")) == 1
        raw = await db.fetchall("SELECT intent_json FROM mw_operation_receipts")
        assert all("fake-tracker-passkey" not in item["intent_json"] for item in raw)
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("remote_task", "state", "code"),
    (
        ({"url": f"magnet:?xt=urn:btih:{_HASH}", "info_hash": _HASH, "wp_path_id": "9"}, "waiting_review", "OFFLINE_DESTINATION_UNPROVEN"),
        ({"url": f"magnet:?xt=urn:btih:{_HASH}", "info_hash": "b" * 40}, "failed", "OFFLINE_LIST_INCOMPLETE"),
        ({"url": f"magnet:?xt=urn:btih:{_HASH}"}, "failed", "OFFLINE_LIST_INCOMPLETE"),
        (_ED2K_TASK | {"info_hash": "0" * 32}, "failed", "OFFLINE_LIST_INCOMPLETE"),
    ),
    ids=("existing", "conflicting-magnet", "missing-magnet-hash", "conflicting-ed2k"),
)
async def test_offline_preflight_keeps_unproven_or_existing_task_undispatched(tmp_path, remote_task, state, code):
    class ExistingTaskDrive(OfflineDrive):
        async def offline_page(self, binding_id, page):
            response = await super().offline_page(binding_id, page)
            if page == 2:
                response["tasks"].append(remote_task)
            return response

    drive = ExistingTaskDrive(include_ed2k=True)
    path = tmp_path / "offline-preflight.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: 1000)
        key, job_id = await _seed_acquisition(db, jobs, offline)
        assert await _runner(jobs, offline).run_once(1000)
        job = await jobs.get(job_id)
        assert (job["state"], job["error"]["code"]) == (state, code), job
        assert (await offline.receipts.get(key))["state"] == "prepared"
        assert drive.pages_seen == [1, 2]
        assert drive.submitted == []
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("available", "code"), [(700, "TARGET_SPACE_LOW"), (OSError("space read interrupted"), "TARGET_SPACE_UNKNOWN")])
async def test_shared_offline_rechecks_subscribers_before_cloud_write_and_allows_new_run(tmp_path, available, code):
    from services.media_workflows.acquisition.operations import offline_operation_key
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "capacity.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = OfflineDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        jobs = runtime.jobs
        await runtime.db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','env','verified',0)"
        )
        owner = "library:default"
        secret = await runtime.secrets.put(
            {"magnet": f"magnet:?xt=urn:btih:{_HASH}&tr=https://tracker.invalid/fake-tracker-passkey"},
            purpose="share_access",
            owner_ref=owner,
            created_at_ms=jobs.clock(),
        )
        request = CloudDownloadRequest(
            offline_operation_key("binding", _HASH),
            MagnetCandidate("candidate", _HASH, secret, MediaEvidence("Film", 2025, (), {}, 0.99, ()), ()),
            "binding",
            "0",
            owner,
        )

        async def attach(label, minimum):
            snapshot = {"target": {"binding_id": "binding", "root_id": "0"}, "policy": {"space_guard": {"enabled": True, "min_free_bytes": minimum}}}
            await jobs.create(JobCommand("subscription.run", label, label, {"subscription": snapshot}, 1, owner, _CONTEXT, priority=100))
            claim = await jobs.claim("parent", jobs.clock(), 120_000)
            return claim, await runtime.pipeline.offline.submit_or_attach(claim, request)

        first, child = await attach("one", 512)
        second, shared = await attach("two", 1024)
        assert shared == child
        drive.free_bytes = available
        assert await runtime.runner.run_once()
        result = await jobs.get(child)
        assert result["state"] == "failed" and result["error"]["code"] == code, result
        assert drive.calls == [("free_space", "binding")] and drive.submitted == []
        assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts WHERE job_id=?", (child,))
        await jobs.finish(first, "failed", {})
        await jobs.finish(second, "failed", {})

        drive.free_bytes = 1024
        _, retry = await attach("fresh-run", 1024)
        assert retry == child
        assert await runtime.runner.run_once()
        assert (await jobs.get(child))["state"] == "waiting_external"
        assert len(drive.submitted) == 1


@pytest.mark.asyncio
async def test_cancel_before_staging_never_dispatches_cloud_writes(tmp_path):
    path = tmp_path / "cancelled.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    drive = OfflineDrive()
    db = await Db.open(path)
    try:
        jobs, offline = _build(db, drive, vault, lambda: 1000)
        acquisition = await jobs.create(
            JobCommand(
                "acquisition.offline",
                "test",
                "test",
                {
                    "operation_key": "offline:test",
                    "binding_id": "binding",
                    "staging_parent_id": "0",
                    "infohash": _HASH,
                    "candidate_id": "candidate",
                    "magnet_secret_ref": "secret-missing",
                    "evidence": {"title": "Film", "year": None, "episodes": [], "quality": {}, "confidence": 0.9, "reasons": []},
                },
                1,
                "library:default",
                _CONTEXT,
            )
        )
        await db.execute("UPDATE mw_jobs SET state='cancel_requested',cancel_requested_at_ms=1000 WHERE job_id=?", (acquisition.job_id,))
        registry = JobRegistry()
        registry.register("acquisition.offline", offline.handle, control=offline.control)
        runner = JobRunner(jobs, registry, worker_id="control", lease_ms=5000, heartbeat_ms=100)
        assert await runner.run_once()
        assert (await jobs.get(acquisition.job_id))["state"] == "cancelled"
        assert drive.calls == [] and drive.submitted == []
    finally:
        await db.close()
