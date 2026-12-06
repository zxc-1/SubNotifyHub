from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException, Request

from admin.routes import router as admin_router
from admin.routes_base import get_admin_user
from api.media_playback import router as playback_router
from core.middleware.response_envelope import add_response_envelope_middleware
from integrations.media_workflows.pan115_drive import Pan115Drive
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.runtime import MediaWorkflowsRuntime


async def advance_job(runner, jobs, job_id, *, now=None, child_kind=None, states=None):
    """Drive durable dependencies until the requested behavior boundary is reached."""
    from domain.media_workflows.states import TERMINAL_JOB_STATES

    now = [jobs.clock()] if now is None else now
    jobs.clock = runner._clock = lambda: now[0]
    states = set(states) if states is not None else TERMINAL_JOB_STATES | {"waiting_review"}
    for _ in range(100):
        job = await jobs.get(job_id)
        if child_kind:
            for child_id in (job["result"] or {}).get("dependency_job_ids", []):
                child = await jobs.get(child_id)
                if child["kind"] == child_kind:
                    return child
            assert job["state"] not in TERMINAL_JOB_STATES | {"waiting_review"}, job
        elif job["state"] in states:
            return job
        if not await runner.run_once(now[0]):
            now[0] += 5000
    pytest.fail(f"Job did not reach the requested boundary: {job}")


async def unsettled_operation(db, jobs, kind: str, intent: dict, *, binding_id: str = "binding") -> str:
    """Leave one operation of another, parked job on the account with an unknown outcome; returns that job's ID.

    The job waits for review far in the future, so no runner picks it up while the test looks at other work.
    """
    import json
    from uuid import uuid4

    from domain.media_workflows.models import CommandContext, JobCommand

    context = CommandContext("admin:other", "admin_api", "other", "trace-other", "native:test")
    key = "unsettled_" + uuid4().hex
    async with db.transaction() as tx:
        job = await jobs.create_in(tx, JobCommand("directory.action", binding_id, key, {}, 1, "library:default", context))
        await tx.execute(
            "UPDATE mw_jobs SET state='waiting_review',error_code='OPERATION_OUTCOME_UNKNOWN',available_at_ms=? WHERE job_id=?", (2**62, job.job_id)
        )
        await tx.execute("INSERT INTO mw_job_steps(job_id,step_key,ordinal,state,updated_at_ms) VALUES (?,'entry:0',0,'running',0)", (job.job_id,))
        await tx.execute(
            """INSERT INTO mw_operation_receipts(operation_key,job_id,step_key,kind,binding_id,state,request_digest,intent_json,updated_at_ms)
               VALUES (?,?,'entry:0',?,?,'unknown','digest',?,0)""",
            (key, job.job_id, kind, binding_id, json.dumps(intent)),
        )
    return job.job_id


def add_test_migration(monkeypatch, tmp_path: Path, sql: str = "CREATE TABLE mw_test_upgrade (value INTEGER);\n") -> str:
    """Register one more migration after the shipped ones, so upgrade paths can be tested on the single baseline.

    Copies the shipped scripts into tmp_path and points the migration module there; returns the new script's name.
    """
    from services.media_workflows import migrations

    sql_dir = tmp_path / "migrations-sql"
    sql_dir.mkdir(exist_ok=True)
    for name in migrations.SCRIPTS:
        (sql_dir / name).write_bytes((migrations.SQL_DIR / name).read_bytes())
    name = f"{len(migrations.SCRIPTS) + 1:03d}_test_upgrade.sql"
    (sql_dir / name).write_text(sql, encoding="utf-8")
    monkeypatch.setattr(migrations, "SQL_DIR", sql_dir)
    monkeypatch.setattr(migrations, "SCRIPTS", (*migrations.SCRIPTS, name))
    return name


def iso_ms(value: str) -> int:
    """Exact epoch milliseconds of an API timestamp such as next_run_at."""
    return (datetime.fromisoformat(value) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(milliseconds=1)


def build_test_app(
    db_path: Path, *, enabled: bool, authenticated: bool = True, drive_factory=Pan115Drive, allowed_roots=(), background: bool = False
) -> FastAPI:
    settings = SimpleNamespace(
        MEDIA_WORKFLOWS_ENABLED=enabled,
        MEDIA_SUBSCRIPTION_BACKEND="mediahelp",
        MEDIA_WORKFLOWS_DB_PATH=str(db_path),
        MEDIA_STRM_ALLOWED_ROOTS=list(allowed_roots),
        NOTIFIER_DRY_RUN=True,
    )
    runtime = MediaWorkflowsRuntime(settings, background=background, drive_factory=drive_factory)

    @asynccontextmanager
    async def lifespan(app):
        await runtime.start()
        app.state.media_telegram = runtime.telegram
        try:
            yield
        finally:
            await runtime.stop()

    app = FastAPI(lifespan=lifespan)
    app.state.media_workflows = runtime

    def test_user(request: Request):
        if not authenticated:
            raise HTTPException(401)
        return "media-admin"

    app.dependency_overrides[get_admin_user] = test_user
    app.include_router(admin_router)
    app.include_router(playback_router)
    add_response_envelope_middleware(app)
    return app


@pytest_asyncio.fixture
async def media_client(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.runtime = app.state.media_workflows
        yield client
