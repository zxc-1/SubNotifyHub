"""Check a MediaHelp cutover or inspect and apply native media retention."""

import argparse
import asyncio
import json
import sqlite3
from contextlib import ExitStack
from pathlib import Path

from pydantic import BaseModel, ConfigDict, NonNegativeInt

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.states import CONTROL_JOB_STATES
from integrations.media_workflows.sqlite_readonly import read_snapshot
from services.media_workflows.db import Db
from services.media_workflows.jobs.retention import RetentionService, offline_maintenance_guard
from services.media_workflows.migrations import _required as _schema_required
from services.media_workflows.stores.outbox import _OUTBOX_ROWS


class _LegacyState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    scheduler_paused: bool
    hotlist_submissions_paused: bool
    entry_writes_paused: bool
    active_writes: NonNegativeInt
    unknown_writes: NonNegativeInt
    pending_permits: NonNegativeInt


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Ambiguous legacy state")
    return fields


def _native_cutover_state(connection: sqlite3.Connection, direction: str) -> dict:
    row = connection.execute(
        """SELECT runtime_instance_id, revision, scheduler_paused, queue_paused,
                  (SELECT COUNT(*) FROM mw_operation_receipts WHERE state IN ('dispatched','unknown'))
           FROM mw_runtime_control WHERE singleton=1"""
    ).fetchone()
    if row is None:
        raise ValueError("Missing native runtime control")
    instance, revision, scheduler_paused, queue_paused, pending = row
    if (
        not isinstance(instance, str)
        or not instance
        or type(revision) is not int
        or revision < 1
        or scheduler_paused not in (0, 1)
        or queue_paused not in (0, 1)
    ):
        raise ValueError("Invalid native runtime control")
    native = {
        "backend_instance_id": f"native:{instance}",
        "queue_revision": revision,
        "scheduler_paused": bool(scheduler_paused),
        "pending_unknown_count": pending,
    }
    if direction == "rollback":
        active_jobs = dict.fromkeys(("running", *sorted(CONTROL_JOB_STATES)), 0)
        placeholders = ",".join("?" for _ in active_jobs)
        active_jobs.update(connection.execute(f"SELECT state, count(*) FROM mw_jobs WHERE state IN ({placeholders}) GROUP BY state", tuple(active_jobs)))
        outbox = {kind: dict.fromkeys(("pending", "dispatching", "unknown"), 0) for kind in ("notify", "emby.refresh")}
        for kind, state, count in connection.execute(
            f"""SELECT kind,effective_state,count(*) FROM {_OUTBOX_ROWS}
                WHERE effective_state IN ('pending','dispatching','unknown') GROUP BY kind,effective_state"""
        ):
            outbox[kind][state] = count
        native.update(queue_paused=bool(queue_paused), active_jobs=active_jobs, outbox=outbox)
    return native


def _legacy_reasons(legacy: _LegacyState, native: dict) -> list[str]:
    """Scheduler overlap and legacy writer blockers, in report order."""
    reasons = []
    if not legacy.scheduler_paused and not native["scheduler_paused"]:
        reasons.append("SCHEDULER_OVERLAP")
    elif not legacy.scheduler_paused:
        reasons.append("LEGACY_SCHEDULER_ACTIVE")
    elif not native["scheduler_paused"]:
        reasons.append("NATIVE_SCHEDULER_ACTIVE")
    if not legacy.hotlist_submissions_paused:
        reasons.append("LEGACY_HOTLIST_ACTIVE")
    if not legacy.entry_writes_paused:
        reasons.append("LEGACY_ENTRIES_OPEN")
    if legacy.active_writes:
        reasons.append("LEGACY_WRITES_ACTIVE")
    if legacy.unknown_writes:
        reasons.append("LEGACY_WRITES_UNKNOWN")
    if legacy.pending_permits:
        reasons.append("LEGACY_PERMITS_PENDING")
    return reasons


def _rollback_reasons(native: dict) -> list[str]:
    """Native work that must drain before switching back to MediaHelp."""
    reasons = []
    if not native["queue_paused"]:
        reasons.append("NATIVE_QUEUE_ACTIVE")
    if any(native["active_jobs"].values()):
        reasons.append("NATIVE_JOBS_ACTIVE")
    if any(counts["pending"] for counts in native["outbox"].values()):
        reasons.append("NATIVE_OUTBOX_PENDING")
    if any(counts["dispatching"] for counts in native["outbox"].values()):
        reasons.append("NATIVE_OUTBOX_DISPATCHING")
    return reasons


def _check_cutover(db: Path, legacy_state: Path, direction: str) -> dict:
    try:
        with legacy_state.open(encoding="utf-8") as source:
            legacy = _LegacyState.model_validate(json.load(source, object_pairs_hook=_unique_fields))
    except (OSError, ValueError):
        return {"ready": False, "reasons": ["LEGACY_STATE_UNKNOWN"]}
    try:
        native = read_snapshot(db, lambda connection: _native_cutover_state(connection, direction))
    except (OSError, sqlite3.DatabaseError, ValueError):
        return {"ready": False, "reasons": ["NATIVE_STATE_UNKNOWN"]}
    reasons = _legacy_reasons(legacy, native)
    if native["pending_unknown_count"]:
        reasons.append("NATIVE_WRITES_UNRESOLVED")
    if direction == "rollback":
        reasons.extend(_rollback_reasons(native))
    return {"ready": not reasons, "reasons": reasons, "direction": direction, "legacy": legacy.model_dump(), "native": native}


async def _run(args: argparse.Namespace) -> dict:
    with ExitStack() as stack:
        if args.action == "retention-apply":
            try:
                stack.enter_context(offline_maintenance_guard(args.db))
            except FileNotFoundError as exc:
                raise _schema_required() from exc
        db = await Db.open(args.db)
        try:
            retention = RetentionService(db)
            if args.action == "status":
                return await retention.status()
            if args.action == "retention-preview":
                return await retention.preview()
            return await retention.apply(args.digest)
        finally:
            await db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("status", "retention-preview", "retention-apply", "cutover-check"):
        command = actions.add_parser(action)
        command.add_argument("--db", type=Path, required=True)
        if action == "retention-apply":
            command.add_argument("--digest", required=True)
        if action == "cutover-check":
            command.add_argument("--legacy-state", type=Path, required=True, help="Redacted legacy scheduler and writer observations in JSON")
            command.add_argument(
                "--direction", choices=("forward", "rollback"), default="forward", help="Use rollback before switching from native to MediaHelp"
            )
    args = parser.parse_args(argv)
    try:
        result = _check_cutover(args.db, args.legacy_state, args.direction) if args.action == "cutover-check" else asyncio.run(_run(args))
    except MediaWorkflowError as exc:
        print(json.dumps({"code": exc.code, "message": exc.message}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if args.action == "cutover-check" and not result["ready"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
