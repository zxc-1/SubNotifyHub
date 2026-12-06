import asyncio
from datetime import UTC, datetime
from threading import Event

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore


def ms(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)


async def add_subscriptions(db, *subscription_ids):
    """Subscription rows the scheduler's events can point at."""
    await db.execute(
        """INSERT OR IGNORE INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms)
           VALUES('b','pan115','p','env','verified',0)"""
    )
    for tmdb_id, subscription_id in enumerate(subscription_ids, 1):
        await db.execute(
            """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,binding_id,
                   target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
               VALUES(?,'library:default','admin:test','admin_api','tv',?,'Show','b','0','{}','{}','active','unknown',0,0)""",
            (subscription_id, tmdb_id),
        )


def subscription_scheduler(db):
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.schedules import ScheduleStore

    jobs = JobStore(db)

    async def submit_in(tx, occurrence):
        command = JobCommand(
            "subscription.run", occurrence.subject_id, f"schedule:{occurrence.due_at_ms}", {}, occurrence.config_revision, "library:default", occurrence.context
        )
        return (await jobs.create_in(tx, command)).job_id

    return Scheduler(ScheduleStore(db), {"subscription": submit_in})


def test_coalesce_counts_each_utc_occurrence_once():
    from services.media_workflows.jobs.scheduler import coalesce_due

    assert coalesce_due((2000, 1000, 2000, 3000)) == (3000, 3)
    assert coalesce_due(()) == (None, 0)


def test_cron_skips_nonexistent_times_and_runs_both_folds_in_utc_order():
    from services.media_workflows.stores.schedules import CronSchedule

    spring = CronSchedule("30 2 * * *", "America/New_York")
    assert spring.next_after(ms("2026-03-08T00:00")) == ms("2026-03-09T06:30")
    fall = CronSchedule("0,30 1 * * *", "America/New_York")
    moments = [
        ms("2026-11-01T05:00"),
        ms("2026-11-01T05:30"),
        ms("2026-11-01T06:00"),
        ms("2026-11-01T06:30"),
    ]
    start = ms("2026-11-01T04:59")
    for moment in moments:
        start = fall.next_after(start)
        assert start == moment
    assert fall.coalesced(moments[1], moments[2]) == (moments[2], 2)
    assert fall.coalesced(moments[1], moments[3]) == (moments[3], 3)
    assert fall.coalesced(moments[0], moments[1]) == (moments[1], 2)


def test_legacy_seconds_and_bounded_year():
    from services.media_workflows.stores.schedules import CronSchedule

    start = ms("2026-11-27T23:59:50")
    schedule = CronSchedule("0 8 * * * 15,40", "Asia/Shanghai")
    assert schedule.next_after(start) == ms("2026-11-28T00:00:15")
    assert schedule.next_after(ms("2026-11-28T00:00:15")) == ms("2026-11-28T00:00:40")
    bounded = CronSchedule("0 8 28 11 * 15 2026", "Asia/Shanghai")
    assert bounded.next_after(start) == ms("2026-11-28T00:00:15")
    assert bounded.next_after(ms("2026-11-28T00:00:15")) is None
    with pytest.raises(MediaWorkflowError) as err:
        CronSchedule("0 8 * * *", "")
    assert err.value.code == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_scheduler_coalesces_across_connections_and_respects_scheduler_pause(tmp_path):
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.schedules import ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    due = ms("2026-01-01T00:03")
    first, second = await Db.open(path), await Db.open(path)
    try:
        schedules = ScheduleStore(first)
        async with first.transaction() as tx:
            schedule_id = await schedules.upsert_in(tx, "strm_profile", "profile", "* * * * *", "UTC", True, now_ms=due - 180_000)
            assert await schedules.upsert_in(tx, "strm_profile", "profile", "* * * * *", "UTC", True, now_ms=due) == schedule_id
            await tx.execute("UPDATE mw_runtime_control SET scheduler_paused=1")
        calls = []

        def build(jobs):
            async def run_in(tx, occurrence):
                calls.append(occurrence)
                receipt = await jobs.create_in(
                    tx,
                    JobCommand(
                        kind="library.scan",
                        subject_ref=occurrence.subject_id,
                        dedupe_key=f"{occurrence.schedule_id}:{occurrence.due_at_ms}",
                        payload={"profile_id": occurrence.subject_id},
                        config_revision=occurrence.config_revision,
                        owner_key="library:default",
                        context=occurrence.context,
                    ),
                )
                return receipt.job_id

            return run_in

        left = Scheduler(schedules, {"strm_profile": build(JobStore(first, clock=lambda: due))})
        right = Scheduler(ScheduleStore(second), {"strm_profile": build(JobStore(second, clock=lambda: due))})
        assert await left.tick(due) == 0
        await first.execute("UPDATE mw_runtime_control SET scheduler_paused=0, queue_paused=1")
        assert sorted(await asyncio.gather(left.tick(due), right.tick(due))) == [0, 1]
        assert len(calls) == 1
        assert calls[0].context.actor_key == "system:scheduler"
        occurrence = await first.fetchone("SELECT * FROM mw_schedule_occurrences WHERE schedule_id=?", (schedule_id,))
        assert (occurrence["due_at_ms"], occurrence["coalesced_count"]) == (due, 3)
        job = await first.fetchone("SELECT * FROM mw_jobs WHERE job_id=?", (occurrence["job_id"],))
        assert (job["kind"], job["origin"], job["state"]) == ("library.scan", "scheduler", "queued")
        assert (await first.fetchone("SELECT next_run_at_ms FROM mw_schedules"))[0] == due + 60_000
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("change", "expected_count"), [("pause", 6), ("reschedule", 2)])
async def test_admin_can_change_schedule_during_catchup_and_restart_without_stale_jobs(tmp_path, monkeypatch, change, expected_count):
    from services.media_workflows.stores.schedules import CronSchedule, ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = ms("2026-01-01T00:03")
    db, admin = await Db.open(path), await Db.open(path)
    try:
        scheduler = subscription_scheduler(db)
        async with db.transaction() as tx:
            await scheduler.schedules.upsert_in(tx, "subscription", "sub", "* * * * *", "UTC", True, now_ms=now - 180_000)

        started, updated = asyncio.Event(), Event()
        loop = asyncio.get_running_loop()
        coalesced = CronSchedule.coalesced

        def during_update(clock, first_ms, through_ms):
            loop.call_soon_threadsafe(started.set)
            assert updated.wait(timeout=3), "Cron catch-up prevented the admin update from committing"
            return coalesced(clock, first_ms, through_ms)

        with monkeypatch.context() as patch:
            patch.setattr(CronSchedule, "coalesced", during_update)
            tick = asyncio.create_task(scheduler.tick(now))
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                if change == "pause":
                    await admin.execute("UPDATE mw_runtime_control SET scheduler_paused=1")
                else:
                    async with admin.transaction() as tx:
                        await ScheduleStore(admin).upsert_in(tx, "subscription", "sub", "*/2 * * * *", "UTC", True, now_ms=now)
            finally:
                updated.set()
                submitted = await tick

        assert submitted == 0
        assert await db.fetchall("SELECT job_id FROM mw_jobs") == []
        assert await db.fetchall("SELECT job_id FROM mw_schedule_occurrences") == []

        await db.close()
        db = await Db.open(path)
        if change == "pause":
            await admin.execute("UPDATE mw_runtime_control SET scheduler_paused=0")
        restarted = subscription_scheduler(db)
        later = now + 180_000
        assert await restarted.tick(later) == 1
        assert await restarted.tick(later) == 0
        occurrence = await db.fetchone("SELECT due_at_ms,coalesced_count FROM mw_schedule_occurrences JOIN mw_jobs USING(job_id)")
        assert tuple(occurrence) == (later, expected_count)
    finally:
        await db.close()
        await admin.close()


@pytest.mark.asyncio
async def test_overlapping_ticks_count_only_occurrences_left_by_earlier_tick(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = ms("2026-01-01T00:03")
    db = await Db.open(path)
    try:
        later, earlier = subscription_scheduler(db), subscription_scheduler(db)
        async with db.transaction() as tx:
            await later.schedules.upsert_in(tx, "subscription", "sub", "* * * * *", "UTC", True, now_ms=now - 180_000)

        read_due = later.schedules.due

        async def earlier_tick_commits(now_ms, subject_types):
            candidates = await read_due(now_ms, subject_types)
            assert await earlier.tick(now_ms - 60_000) == 1
            return candidates

        with monkeypatch.context() as patch:
            patch.setattr(later.schedules, "due", earlier_tick_commits)
            await later.tick(now)
        await later.tick(now)
        rows = await db.fetchall("SELECT due_at_ms,coalesced_count FROM mw_schedule_occurrences ORDER BY due_at_ms")
        assert [tuple(row) for row in rows] == [(now - 60_000, 2), (now, 1)]
        assert (await db.fetchone("SELECT COUNT(*) FROM mw_jobs"))[0] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_a_crashing_handler_rolls_back_its_job_and_waits_for_the_next_occurrence(tmp_path):
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.events import EventStore
    from services.media_workflows.stores.schedules import ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = ms("2026-01-01T00:01")
    db = await Db.open(path)
    try:
        schedules = ScheduleStore(db)
        await add_subscriptions(db, "sub")
        async with db.transaction() as tx:
            await schedules.upsert_in(tx, "subscription", "sub", "* * * * *", "UTC", True, now_ms=now - 60_000)

        async def fail_in(tx, occurrence):
            await JobStore(db, clock=lambda: now).create_in(
                tx, JobCommand("subscription.run", "sub", "schedule:test", {}, 1, "library:default", occurrence.context)
            )
            raise RuntimeError("schedule command interrupted")

        scheduler = Scheduler(schedules, {"subscription": fail_in}, events=EventStore(db))
        assert await scheduler.tick(now) == 0
        assert (await db.fetchone("SELECT next_run_at_ms FROM mw_schedules"))[0] == now + 60_000
        assert await db.fetchall("SELECT * FROM mw_schedule_occurrences") == []
        assert await db.fetchall("SELECT * FROM mw_jobs") == []
        event = await db.fetchone("SELECT event_type,level,code,subscription_id FROM mw_job_events")
        assert tuple(event) == ("log.recorded", "ERROR", "SCHEDULE_HANDLER_FAILED", "sub")
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_one_schedule_that_cannot_start_is_recorded_and_skipped_while_the_others_still_run(tmp_path):
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.events import EventStore
    from services.media_workflows.stores.schedules import ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = ms("2026-01-01T00:01")
    db = await Db.open(path)
    try:
        schedules = ScheduleStore(db)
        await add_subscriptions(db, "broken", "healthy")
        async with db.transaction() as tx:
            for subject in ("broken", "healthy"):
                await schedules.upsert_in(tx, "subscription", subject, "* * * * *", "UTC", True, now_ms=now - 60_000)
        jobs = JobStore(db, clock=lambda: now)

        async def submit_in(tx, occurrence):
            if occurrence.subject_id == "broken":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "cloud binding is unavailable")
            command = JobCommand("subscription.run", occurrence.subject_id, f"schedule:{occurrence.due_at_ms}", {}, 1, "library:default", occurrence.context)
            return (await jobs.create_in(tx, command)).job_id

        scheduler = Scheduler(schedules, {"subscription": submit_in}, events=EventStore(db))
        assert await scheduler.tick(now) == 1
        rows = {row["subject_id"]: row["next_run_at_ms"] for row in await db.fetchall("SELECT subject_id,next_run_at_ms FROM mw_schedules")}
        assert rows == {"broken": now + 60_000, "healthy": now + 60_000}
        assert [row["subject_ref"] for row in await db.fetchall("SELECT subject_ref FROM mw_jobs")] == ["healthy"]
        event = await db.fetchone("SELECT level,code,subscription_id FROM mw_job_events WHERE event_type='log.recorded'")
        assert tuple(event) == ("WARNING", "CREDENTIAL_UNAVAILABLE", "broken")
        # 同一时刻再跑一轮：坏掉的那个已经推到下一分钟，不再重试也不抛错
        assert await scheduler.tick(now) == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_a_busy_database_leaves_the_schedule_due_for_the_next_tick(tmp_path):
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.stores.schedules import ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = ms("2026-01-01T00:01")
    db = await Db.open(path)
    try:
        schedules = ScheduleStore(db)
        async with db.transaction() as tx:
            await schedules.upsert_in(tx, "subscription", "sub", "* * * * *", "UTC", True, now_ms=now - 60_000)

        async def busy_in(tx, occurrence):
            raise MediaWorkflowError("MEDIA_DB_BUSY", "database is busy", retryable=True)

        with pytest.raises(MediaWorkflowError) as busy:
            await Scheduler(schedules, {"subscription": busy_in}).tick(now)
        assert busy.value.code == "MEDIA_DB_BUSY"
        assert (await db.fetchone("SELECT next_run_at_ms FROM mw_schedules"))[0] == now
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_definition_stats_separate_enabled_and_total_per_subject(tmp_path):
    from services.media_workflows.stores.schedules import ScheduleStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        async with db.transaction() as tx:
            await tx.execute(
                "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
                "VALUES ('pan','pan115','p','ref','verified',0)"
            )
            for profile, enabled, archived in (("live", 1, None), ("off", 0, None), ("old", 0, 10)):
                await tx.execute(
                    """INSERT INTO mw_strm_profiles(profile_id,name,binding_id,cloud_root_id,output_root,mode,options_json,
                        enabled,created_at_ms,updated_at_ms,archived_at_ms) VALUES (?,?,'pan','0','/strm','raw','{}',?,0,0,?)""",
                    (profile, profile, enabled, archived),
                )
            for tmdb, status, owner in ((1, "active", "default"), (2, "paused", "default"), (3, "archived", "default"), (4, "active", "other")):
                await tx.execute(
                    """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,title,
                        binding_id,target_root_id,selection_json,policy_json,lifecycle,completion,created_at_ms,updated_at_ms)
                        VALUES (?,?,'admin:actor','admin_api','movie',?,'Name','pan','0','{}','{}',?,'unknown',0,0)""",
                    (str(tmdb), f"library:{owner}", tmdb, status),
                )
        assert await ScheduleStore(db).statistics() == {
            "subscription": {"total": 2, "enabled": 1},
            "strm_profile": {"total": 2, "enabled": 1},
            "telegram_command": {"total": 0, "enabled": 0},
        }
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_strm_schedule_enqueues_scan_and_generates_from_its_result(tmp_path):
    from application.usecases.media_workflows.strm import StrmCommands, StrmHandlers
    from domain.media_workflows.models import CloudEntry
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.jobs.scheduler import Scheduler
    from services.media_workflows.library.scanner import Scanner
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.library import LibraryStore
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.stores.secrets import SecretsStore
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from services.media_workflows.strm.cleanup import StrmCleanup
    from services.media_workflows.strm.generator import StrmGenerator
    from services.media_workflows.strm.grants import GrantService
    from services.media_workflows.strm.writer import ArtifactWriter
    from tests.media_workflows_fake_drive import FakeDrive

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','ref','verified',0)"
        )
        now = ms("2026-01-01T00:02")
        jobs, profiles, schedules, plans = JobStore(db, clock=lambda: now), StrmStore(db), ScheduleStore(db), PlanStore(db)
        drive = FakeDrive()
        drive.add(CloudEntry("binding", "root", "0", "Library", True, 0, None, None, None))
        drive.add(CloudEntry("binding", "file", "root", "Film.mkv", False, 100, None, "pick", None))
        grants = GrantService(db, SecretsStore(db, vault))
        writer = ArtifactWriter(db, jobs, (tmp_path,), grants)
        generator = StrmGenerator(db, profiles, writer, grants, drive)
        scanner = Scanner(LibraryStore(db, jobs), drive)
        commands = StrmCommands(db, profiles, jobs, IdempotencyStore(db, vault), plans, schedules, drive, (tmp_path,))
        handlers = StrmHandlers(generator, StrmCleanup(db, writer, grants, drive), plans, OutboxStore(db))
        registry = JobRegistry()
        handlers.register(registry)

        async def scan_then_generate(execution):
            outcome = await scanner.handle(execution)
            if outcome.state == "succeeded":
                await commands.follow_scan(execution, outcome.result["snapshot_id"])
            return outcome

        registry.register("library.scan", scan_then_generate)
        target = tmp_path / "strm"
        async with db.transaction() as tx:
            profile = await profiles.create(
                StrmProfile(name="Library", binding_id="binding", cloud_root_id="root", output_root=str(target), base_url="https://media.example.test"),
                tx=tx,
            )
            schedule_id = await schedules.upsert_in(tx, "strm_profile", profile["profile_id"], "* * * * *", "UTC", True, now_ms=now - 120_000)
        scheduler = Scheduler(schedules, {"strm_profile": commands.schedule_in})
        assert await scheduler.tick(now) == 1
        assert await scheduler.tick(now) == 0
        occurrence = await db.fetchone("SELECT * FROM mw_schedule_occurrences WHERE schedule_id=?", (schedule_id,))
        assert occurrence["coalesced_count"] == 2
        assert await db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='strm.generate'") is None

        runner = JobRunner(jobs, registry, worker_id="test", lease_ms=500, heartbeat_ms=100)
        assert await runner.run_once(now)
        scan = await jobs.get(occurrence["job_id"])
        assert scan["state"] == "succeeded"
        generation = await db.fetchone("SELECT job_id,parent_job_id FROM mw_jobs WHERE kind='strm.generate'")
        assert generation["parent_job_id"] == scan["job_id"]
        assert not target.exists()
        assert await runner.run_once(now)
        assert (await jobs.get(generation["job_id"]))["state"] == "succeeded"
        assert [path.name for path in target.iterdir()] == ["Film.strm"]
        assert len((await profiles.list_artifacts())["items"]) == 1
    finally:
        await db.close()
