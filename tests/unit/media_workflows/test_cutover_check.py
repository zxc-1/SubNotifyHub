import asyncio
import hashlib
import json
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from services.media_workflows.migrations import apply_migrations
from tools.media_workflows_maintenance import main


@pytest.fixture
def cutover(tmp_path):
    database = tmp_path / "native.db"
    asyncio.run(apply_migrations(database))
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE mw_runtime_control SET scheduler_paused=1, revision=2")
    legacy = tmp_path / "legacy-state.json"
    fields = {
        "scheduler_paused": True,
        "hotlist_submissions_paused": True,
        "entry_writes_paused": True,
        "active_writes": 0,
        "unknown_writes": 0,
        "pending_permits": 0,
    }
    legacy.write_text(json.dumps(fields))
    return database, legacy, fields


def check(database, legacy, capsys, *, direction=None):
    args = ["cutover-check", "--db", str(database), "--legacy-state", str(legacy)]
    if direction:
        args.extend(["--direction", direction])
    code = main(args)
    return code, json.loads(capsys.readouterr().out)


def test_cutover_reads_paused_runtime_and_leaves_source_files_alone(cutover, capsys):
    database, legacy, _ = cutover

    def files():
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest()) for p in database.parent.iterdir()}

    before = files()
    code, report = check(database, legacy, capsys)
    assert code == 0 and report["ready"] and report["reasons"] == []
    assert report["native"]["backend_instance_id"].startswith("native:")
    assert report["native"]["queue_revision"] == 2
    assert report["native"]["scheduler_paused"] is True
    assert files() == before


def test_cutover_refuses_overlapping_schedulers_from_live_wal(cutover, capsys):
    database, legacy, fields = cutover
    legacy.write_text(json.dumps({**fields, "scheduler_paused": False}))
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("UPDATE mw_runtime_control SET scheduler_paused=0, revision=3")
        connection.commit()
        code, report = check(database, legacy, capsys)
        assert code == 1 and not report["ready"]
        assert "SCHEDULER_OVERLAP" in report["reasons"]
        assert report["native"]["queue_revision"] == 3
        assert connection.execute("SELECT scheduler_paused FROM mw_runtime_control").fetchone() == (0,)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("scheduler_paused", False, "LEGACY_SCHEDULER_ACTIVE"),
        ("hotlist_submissions_paused", False, "LEGACY_HOTLIST_ACTIVE"),
        ("entry_writes_paused", False, "LEGACY_ENTRIES_OPEN"),
        ("active_writes", 1, "LEGACY_WRITES_ACTIVE"),
        ("unknown_writes", 1, "LEGACY_WRITES_UNKNOWN"),
        ("pending_permits", 1, "LEGACY_PERMITS_PENDING"),
    ],
)
def test_cutover_requires_legacy_writers_to_drain(cutover, capsys, field, value, reason):
    database, legacy, fields = cutover
    legacy.write_text(json.dumps({**fields, field: value}))
    code, report = check(database, legacy, capsys)
    assert code == 1 and not report["ready"] and reason in report["reasons"]


@pytest.mark.parametrize("update", ["missing", "string", "negative", "boolean", "extra", "invalid"])
def test_cutover_rejects_unknown_legacy_state_without_echoing_input(cutover, capsys, update):
    database, legacy, fields = cutover
    if update == "missing":
        del fields["unknown_writes"]
    elif update == "string":
        fields["scheduler_paused"] = "true"
    elif update == "negative":
        fields["pending_permits"] = -1
    elif update == "boolean":
        fields["active_writes"] = False
    else:
        fields["synthetic-private-field"] = "synthetic-private-value"
    legacy.write_text("synthetic-private-value" if update == "invalid" else json.dumps(fields))
    code, report = check(database, legacy, capsys)
    assert code == 1 and not report["ready"] and report["reasons"] == ["LEGACY_STATE_UNKNOWN"]
    assert "synthetic-private" not in str(report)


def test_cutover_rejects_missing_native_database_without_creating_it(cutover, capsys):
    database, legacy, _ = cutover
    missing = database.parent / "missing.db"
    code, report = check(missing, legacy, capsys)
    assert code == 1 and not report["ready"] and report["reasons"] == ["NATIVE_STATE_UNKNOWN"]
    assert not missing.exists()


def test_cutover_requires_unambiguous_legacy_scheduler_evidence(cutover, capsys):
    database, legacy, fields = cutover
    legacy.write_text('{"scheduler_paused": false,' + json.dumps(fields)[1:])
    code, report = check(database, legacy, capsys)
    assert code == 1 and not report["ready"] and report["reasons"] == ["LEGACY_STATE_UNKNOWN"]


def test_cutover_requires_paused_native_scheduler_even_after_legacy_stops(cutover, capsys):
    database, legacy, _ = cutover
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE mw_runtime_control SET scheduler_paused=0")
    code, report = check(database, legacy, capsys)
    assert code == 1 and not report["ready"] and report["reasons"] == ["NATIVE_SCHEDULER_ACTIVE"]


def test_cutover_waits_for_native_dispatched_and_unknown_receipts(cutover, capsys):
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore

    database, legacy, _ = cutover

    async def run():
        db = await Db.open(database)
        try:
            jobs = JobStore(db, clock=lambda: 1000)
            receipts = ReceiptStore(db, jobs)
            actor = CommandContext("test", "admin_api", "req", "trace", "native:test")
            job = await jobs.create(JobCommand("plan.execute", "plan", "one", {}, 1, "library:default", actor))
            claim = await jobs.claim("worker", 1000, 5000)
            await jobs.checkpoint(claim, "move", {})
            async with db.transaction() as tx:
                await receipts.prepare_in(tx, "op", job.job_id, "move", "move", {"file_id": "1"}, "digest")
            await receipts.mark_dispatched(claim, "op")
            for state in ("dispatched", "unknown"):
                if state == "unknown":
                    await receipts.mark_unknown(claim, "op", "UPSTREAM_TIMEOUT")
                code, report = check(database, legacy, capsys)
                assert code == 1 and report["reasons"] == ["NATIVE_WRITES_UNRESOLVED"]
                assert report["native"]["pending_unknown_count"] == 1
                code, rollback = check(database, legacy, capsys, direction="rollback")
                assert code == 1 and "NATIVE_WRITES_UNRESOLVED" in rollback["reasons"]
            await receipts.confirm(claim, "op", {"file_id": "1"})
            code, report = check(database, legacy, capsys)
            assert code == 0 and report["native"]["pending_unknown_count"] == 0
        finally:
            await db.close()

    asyncio.run(run())


def test_rollback_cli_requires_paused_queue_and_preserves_forward_import_worker(cutover, capsys):
    database, legacy, _ = cutover
    code, report = check(database, legacy, capsys)
    assert code == 0 and report["ready"]
    command = [
        sys.executable,
        "-m",
        "tools.media_workflows_maintenance",
        "cutover-check",
        "--db",
        str(database),
        "--legacy-state",
        str(legacy),
        "--direction",
        "rollback",
    ]
    process = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert process.returncode == 1, process.stderr
    result = json.loads(process.stdout)
    assert result["reasons"] == ["NATIVE_QUEUE_ACTIVE"] and result["native"]["queue_paused"] is False
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE mw_runtime_control SET queue_paused=1,revision=revision+1")
    process = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    assert result["ready"] and result["direction"] == "rollback" and result["native"]["queue_revision"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "blocks"),
    [
        ("running", True),
        ("waiting_external", True),
        ("reconciling", True),
        ("cancel_requested", True),
        ("queued", False),
        ("waiting_retry", False),
        ("waiting_review", False),
        ("succeeded", False),
    ],
)
async def test_rollback_reports_running_and_control_jobs_even_with_paused_queue(cutover, capsys, state, blocks):
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore

    database, legacy, _ = cutover
    db = await Db.open(database)
    try:
        jobs = JobStore(db, clock=lambda: 1000)
        actor = CommandContext("test", "admin_api", "req", "trace", "native:fixture")
        job = await jobs.create(JobCommand("transfer.execute", "transfer", "fixture", {}, 1, "library:default", actor))
        if state != "queued":
            claim = await jobs.claim("fixture", 1000, 5000)
            if state == "cancel_requested":
                await jobs.cancel(job.job_id, (await jobs.get(job.job_id))["revision"])
            elif state != "running":
                await jobs.transition(claim, state, available_at_ms=60_000)
        await db.execute("UPDATE mw_runtime_control SET queue_paused=1")
        code, report = check(database, legacy, capsys, direction="rollback")
        assert report["reasons"] == (["NATIVE_JOBS_ACTIVE"] if blocks else [])
        assert code == int(blocks)
        counts = report["native"]["active_jobs"]
        assert sum(counts.values()) == int(blocks) and counts.get(state, 0) == int(blocks)
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "channel"), [("notify", "telegram"), ("emby.refresh", "emby")])
async def test_rollback_reports_auto_dispatch_and_separately_counts_unknown_deliveries(cutover, capsys, kind, channel):
    from ports.notification_delivery import ChannelReceipt, DeliveryPart, DeliveryPlan
    from services.media_workflows.db import Db
    from services.media_workflows.stores.outbox import OutboxStore
    from tests.unit.media_workflows.test_delivery_outbox import seed

    database, legacy, _ = cutover
    db = await Db.open(database)
    try:
        part = DeliveryPart("part", channel, "fixture-private-destination", "1", "fixture-private-content", None)
        outbox = OutboxStore(db, prepare=lambda event: DeliveryPlan(event.event_id, "fixture", (part,)), clock=lambda: 1000)
        event_id = await seed(outbox, kind=kind)
        await db.execute("UPDATE mw_runtime_control SET queue_paused=1")

        def expect(state, reasons):
            code, report = check(database, legacy, capsys, direction="rollback")
            assert code == int(bool(reasons)) and report["reasons"] == reasons
            assert report["native"]["outbox"][kind] == {name: int(name == state) for name in ("pending", "dispatching", "unknown")}
            assert "fixture-private" not in str(report)

        expect("pending", ["NATIVE_OUTBOX_PENDING"])
        dispatch = await outbox.claim(1000, "delivery", lease_ms=5000)
        expect("dispatching", ["NATIVE_OUTBOX_DISPATCHING"])
        await outbox.record(dispatch, ChannelReceipt("part", "unknown", code="DELIVERY_OUTCOME_UNKNOWN"), 1001)
        expect("unknown", [])
        if kind == "emby.refresh":
            await db.execute(
                """UPDATE mw_outbox SET state='failed',receipt_json=json_set(receipt_json,'$.parts[0].state','rejected_before_send',
                   '$.parts[0].code','EMBY_REFRESH_REJECTED') WHERE event_id=?""",
                (event_id,),
            )
            expect("unknown", [])
    finally:
        await db.close()
