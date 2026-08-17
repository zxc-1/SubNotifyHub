"""SQLite ledger for immutable clean plans and phase transitions."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Mapping

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.exceptions.base import ConfigurationError
from services.dedup.models.clean_plan import CleanExecutionItem, CleanExecutionResult, CleanPlan

try:  # pragma: no cover - import guard
    import aiosqlite  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    aiosqlite = None  # type: ignore


class CleanPlanStateConflict(RuntimeError):
    """Raised when a stale executor tries to mutate a plan step."""


class CleanPlanRunning(RuntimeError):
    """Raised when a plan is already claimed by another executor."""


class CleanPlanStore:
    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)

    def _ensure_db_dir(self) -> None:
        db_dir = os.path.dirname(self._db_path)
        if db_dir:
            Path(db_dir).mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        if aiosqlite is None:
            raise ConfigurationError("缺少依赖 aiosqlite：无法使用 clean plan SQLite 存储。")
        self._ensure_db_dir()
        conn = await aiosqlite.connect(self._db_path)
        try:
            conn.row_factory = aiosqlite.Row
            await self._init_schema(conn)
            yield conn
        finally:
            await close_aiosqlite_connection(conn)

    async def _init_schema(self, conn: Any) -> None:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dedup_clean_plans (
                plan_id TEXT PRIMARY KEY,
                plan_version INTEGER NOT NULL,
                task_id TEXT,
                request_json TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                completed_at TEXT
            )
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dedup_clean_steps (
                plan_id TEXT NOT NULL,
                file_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                provenance_json TEXT NOT NULL,
                remote_action TEXT NOT NULL,
                local_action TEXT NOT NULL,
                allowed INTEGER NOT NULL,
                warnings_json TEXT NOT NULL,
                original_path TEXT,
                quarantine_path TEXT,
                source_fingerprint_json TEXT,
                size_bytes INTEGER NOT NULL,
                item_status TEXT NOT NULL,
                remote_state TEXT NOT NULL,
                local_state TEXT NOT NULL,
                remote_error_code TEXT NOT NULL DEFAULT '',
                local_error_code TEXT NOT NULL DEFAULT '',
                remote_result_json TEXT NOT NULL DEFAULT '{}',
                local_result_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (plan_id, file_id),
                UNIQUE (plan_id, ordinal),
                FOREIGN KEY (plan_id) REFERENCES dedup_clean_plans(plan_id) ON DELETE CASCADE
            )
            """
        )
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_clean_plans_status ON dedup_clean_plans(status, expires_at)")
        await conn.commit()

    async def save(self, plan: CleanPlan) -> None:
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute(
                """
                INSERT OR REPLACE INTO dedup_clean_plans
                  (plan_id, plan_version, task_id, request_json, summary_json, status, created_at, expires_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    plan.plan_id,
                    1,
                    plan.task_id,
                    json.dumps(plan.request.to_dict(), ensure_ascii=False),
                    json.dumps(plan.summary.to_dict(), ensure_ascii=False),
                    plan.status,
                    plan.created_at,
                    plan.expires_at,
                ),
            )
            await conn.execute("DELETE FROM dedup_clean_steps WHERE plan_id = ?", (plan.plan_id,))
            for ordinal, item in enumerate(plan.items):
                remote_state = self._initial_phase_state(item.remote_action, item.allowed)
                local_state = self._initial_phase_state(item.local_action, item.allowed)
                await conn.execute(
                    """
                    INSERT INTO dedup_clean_steps
                      (plan_id, file_id, ordinal, provenance_json, remote_action, local_action, allowed,
                       warnings_json, original_path, quarantine_path, source_fingerprint_json, size_bytes,
                       item_status, remote_state, local_state, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        plan.plan_id,
                        item.file_id,
                        ordinal,
                        json.dumps(item.provenance.to_dict(), ensure_ascii=False),
                        item.remote_action,
                        item.local_action,
                        1 if item.allowed else 0,
                        json.dumps(list(item.warnings), ensure_ascii=False),
                        item.original_path,
                        item.quarantine_path,
                        json.dumps(item.source_fingerprint.to_dict(), ensure_ascii=False) if item.source_fingerprint else None,
                        item.size_bytes,
                        item.status,
                        remote_state,
                        local_state,
                        plan.created_at,
                    ),
                )
            await conn.commit()

    async def load(self, plan_id: str) -> CleanPlan | None:
        async with self._connection() as conn:
            return await self._load_with_conn(conn, plan_id)

    async def _load_with_conn(self, conn: Any, plan_id: str) -> CleanPlan | None:
        cursor = await conn.execute("SELECT * FROM dedup_clean_plans WHERE plan_id = ?", (plan_id,))
        plan_row = await cursor.fetchone()
        if plan_row is None:
            return None
        step_cursor = await conn.execute("SELECT * FROM dedup_clean_steps WHERE plan_id = ? ORDER BY ordinal", (plan_id,))
        step_rows = await step_cursor.fetchall()
        data = {
            "plan_id": plan_row["plan_id"],
            "task_id": plan_row["task_id"],
            "request": json.loads(plan_row["request_json"]),
            "summary": json.loads(plan_row["summary_json"]),
            "status": plan_row["status"],
            "created_at": plan_row["created_at"],
            "expires_at": plan_row["expires_at"],
            "items": [self._item_data_from_row(row) for row in step_rows],
        }
        return CleanPlan.from_dict(data)

    async def claim(self, plan_id: str, *, now: str) -> CleanPlan:
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            plan = await self._load_with_conn(conn, plan_id)
            if plan is None:
                raise KeyError(plan_id)
            if plan.status == "expired":
                await conn.commit()
                return plan
            if plan.status == "completed":
                await conn.commit()
                return plan
            if plan.status == "running":
                raise CleanPlanRunning(plan_id)
            if _expires_at_or_before(plan.expires_at, now):
                await conn.execute(
                    "UPDATE dedup_clean_plans SET status = 'expired', completed_at = ? WHERE plan_id = ? AND status = ?",
                    (now, plan_id, plan.status),
                )
                await conn.commit()
                return await self.load(plan_id) or plan
            if plan.status in {"partial", "remote_failed", "local_failed", "remote_unknown"}:
                await conn.commit()
                return plan
            updated = await conn.execute(
                "UPDATE dedup_clean_plans SET status = 'running' WHERE plan_id = ? AND status = 'planned'",
                (plan_id,),
            )
            if updated.rowcount != 1:
                raise CleanPlanStateConflict("CLEAN_PLAN_STATE_CONFLICT")
            await conn.commit()
            return await self.load(plan_id) or plan

    async def mark_phase_started(self, plan_id: str, file_id: str, phase: str, *, expected_state: str, now: str) -> None:
        await self._update_phase_state(plan_id, file_id, phase, expected_state=expected_state, new_state="running", now=now)

    async def mark_phase_succeeded(
        self,
        plan_id: str,
        file_id: str,
        phase: str,
        *,
        result: Mapping[str, object],
        now: str,
        error_code: str = "",
    ) -> None:
        await self._update_phase_state(
            plan_id,
            file_id,
            phase,
            expected_state="running",
            new_state="succeeded",
            now=now,
            result=result,
            error_code=error_code,
        )

    async def mark_phase_failed(self, plan_id: str, file_id: str, phase: str, *, error_code: str, now: str) -> None:
        await self._update_phase_state(plan_id, file_id, phase, expected_state="running", new_state="failed", now=now, error_code=error_code)

    async def finish(self, plan_id: str, status: str, *, now: str) -> None:
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await conn.execute("UPDATE dedup_clean_plans SET status = ?, completed_at = ? WHERE plan_id = ?", (status, now, plan_id))
            await conn.commit()

    async def execution_result(self, plan_id: str) -> CleanExecutionResult | None:
        async with self._connection() as conn:
            cursor = await conn.execute("SELECT status FROM dedup_clean_plans WHERE plan_id = ?", (plan_id,))
            row = await cursor.fetchone()
            if row is None:
                return None
            step_cursor = await conn.execute("SELECT * FROM dedup_clean_steps WHERE plan_id = ? ORDER BY ordinal", (plan_id,))
            steps = await step_cursor.fetchall()
        items = tuple(
            CleanExecutionItem(
                file_id=step["file_id"],
                remote_state=step["remote_state"],
                local_state=step["local_state"],
                remote_error_code=step["remote_error_code"],
                local_error_code=step["local_error_code"],
                original_path=step["original_path"],
                quarantine_path=step["quarantine_path"],
            )
            for step in steps
        )
        success_count = sum(self._step_success(remote_state=item.remote_state, local_state=item.local_state) for item in items)
        failed_count = sum(item.remote_state in {"failed", "unknown"} or item.local_state == "failed" for item in items)
        return CleanExecutionResult(plan_id=plan_id, status=row["status"], items=items, success_count=success_count, failed_count=failed_count)

    async def _update_phase_state(
        self,
        plan_id: str,
        file_id: str,
        phase: str,
        *,
        expected_state: str,
        new_state: str,
        now: str,
        result: Mapping[str, object] | None = None,
        error_code: str = "",
    ) -> None:
        if phase not in {"remote", "local"}:
            raise ValueError(f"unknown phase: {phase}")
        state_col = f"{phase}_state"
        error_col = f"{phase}_error_code"
        result_col = f"{phase}_result_json"
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute(
                f"""
                UPDATE dedup_clean_steps
                SET {state_col} = ?, {error_col} = ?, {result_col} = ?, updated_at = ?
                WHERE plan_id = ? AND file_id = ? AND {state_col} = ?
                """,
                (
                    new_state,
                    error_code,
                    json.dumps(dict(result or {}), ensure_ascii=False),
                    now,
                    plan_id,
                    file_id,
                    expected_state,
                ),
            )
            if cursor.rowcount != 1:
                raise CleanPlanStateConflict("CLEAN_PLAN_STATE_CONFLICT")
            await conn.commit()

    @staticmethod
    def _initial_phase_state(action: str, allowed: bool) -> str:
        if action == "blocked":
            return "blocked"
        if action == "none" or not allowed:
            return "none"
        return "pending"

    @staticmethod
    def _item_data_from_row(row: Any) -> dict[str, Any]:
        return {
            "file_id": row["file_id"],
            "provenance": json.loads(row["provenance_json"]),
            "remote_action": row["remote_action"],
            "local_action": row["local_action"],
            "allowed": bool(row["allowed"]),
            "warnings": json.loads(row["warnings_json"]),
            "original_path": row["original_path"],
            "quarantine_path": row["quarantine_path"],
            "source_fingerprint": json.loads(row["source_fingerprint_json"]) if row["source_fingerprint_json"] else None,
            "size_bytes": row["size_bytes"],
            "status": row["item_status"],
        }

    @staticmethod
    def _step_success(*, remote_state: str, local_state: str) -> bool:
        remote_ok = remote_state in {"none", "blocked", "succeeded"}
        local_ok = local_state in {"none", "blocked", "succeeded"}
        return remote_ok and local_ok and (remote_state == "succeeded" or local_state == "succeeded")


def _expires_at_or_before(expires_at: str, now: str) -> bool:
    expires_at_dt = _parse_iso_datetime(expires_at)
    now_dt = _parse_iso_datetime(now)
    if expires_at_dt is None or now_dt is None:
        # An invalid deadline cannot prove that execution is still authorized.
        return True
    return expires_at_dt <= now_dt


def _parse_iso_datetime(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
