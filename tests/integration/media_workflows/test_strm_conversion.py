import pytest
import pytest_asyncio

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext

pytestmark = pytest.mark.asyncio
CONTEXT = CommandContext("admin:test", "admin_api", "r", "trace", "native:test")
ORIGINAL = b"\xef\xbb\xbfhttp://media.test/stream?old=1#anchor\r\n"
OUTPUT = b"\xef\xbb\xbfhttp://media.test/stream?new=1\r\n"


async def make_runtime(path, local_root):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.db import Db
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore

    db = await Db.open(path)
    jobs = JobStore(db)
    from application.usecases.media_workflows.strm_conversion import KIND, StrmConversionCommands
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner

    commands = StrmConversionCommands(db, jobs, IdempotencyStore(db, MediaSecretVault.open(path)), ReceiptStore(db, jobs), (local_root,))
    registry = JobRegistry()
    registry.register(KIND, commands.handle, control=commands.control)
    return db, commands, JobRunner(jobs, registry, worker_id="fixture", lease_ms=1000, heartbeat_ms=100)


@pytest_asyncio.fixture
async def setup(tmp_path):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.migrations import apply_migrations

    root = tmp_path.resolve() / "root"
    root.mkdir()
    path = tmp_path / "state.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    yield path, root


def request(root):
    return {"scan_dir": str(root), "param_mappings": [{"old_name": "old", "new_name": "new"}]}


async def test_batch_freezes_inputs_and_keeps_changed_file(setup):
    path, root = setup
    good, changed = root / "good.strm", root / "changed.strm"
    good.write_bytes(ORIGINAL)
    good.chmod(0o640)
    changed.write_bytes(ORIGINAL)
    db, commands, runner = await make_runtime(path, root)
    try:
        status, task = await commands.create(CONTEXT, "convert", request(root))
        assert status == 202 and task["total_files"] == 2
        assert await commands.create(CONTEXT, "convert", request(root)) == (status, task)
        job_id = task["task_id"]
        changed.write_bytes(b"http://edit.test/file\n")
        later = root / "later.strm"
        later.write_bytes(ORIGINAL)
        assert await runner.run_once()
        progress = await commands.get(job_id)
        assert (progress["status"], progress["processed_files"], progress["progress"]) == ("partial_success", 2, 100)
        assert good.read_bytes() == OUTPUT and good.stat().st_mode & 0o777 == 0o640
        assert changed.read_bytes() == b"http://edit.test/file\n" and later.read_bytes() == ORIGINAL
        assert (await commands.history())["items"][0]["task_id"] == job_id
        assert (await commands.cleanup(CONTEXT, "cleanup", 0))[1]["deleted_count"] == 1
        assert (await commands.history())["items"] == []
        assert good.read_bytes() == OUTPUT
        assert await commands.create(CONTEXT, "convert", request(root)) == (status, task)
    finally:
        await db.close()


async def test_browser_refuses_symlink_escape_and_keeps_source_files(setup, tmp_path):
    path, root = setup
    external = tmp_path / "outside"
    external.mkdir()
    (external / "outside.strm").write_bytes(ORIGINAL)
    (root / "escape").symlink_to(external, target_is_directory=True)
    inside = root / "film.strm"
    inside.write_bytes(ORIGINAL)
    db, commands, runner = await make_runtime(path, root)
    try:
        assert (await commands.browse(""))["directories"] == [{"name": root.name, "path": str(root)}]
        assert (await commands.browse(str(root)))["directories"] == []
        assert (await commands.samples(str(root)))["params"] == {"old": "1"}
        with pytest.raises(MediaWorkflowError) as error:
            await commands.browse(str(root / "escape"))
        assert error.value.code == "PATH_OUTSIDE_ALLOWED_ROOT"
        (root / "linked.strm").symlink_to(external / "outside.strm")
        with pytest.raises(MediaWorkflowError) as error:
            await commands.create(CONTEXT, "escape", request(root))
        assert error.value.code == "PATH_OUTSIDE_ALLOWED_ROOT"
        assert (external / "outside.strm").read_bytes() == ORIGINAL
        assert inside.read_bytes() == ORIGINAL
    finally:
        await db.close()


async def test_cancelled_queued_conversion_cannot_be_written(setup):
    path, root = setup
    film = root / "film.strm"
    film.write_bytes(ORIGINAL)
    db, commands, runner = await make_runtime(path, root)
    try:
        _, task = await commands.create(CONTEXT, "convert", request(root))
        identifier = task["task_id"]
        assert (await commands.cleanup(CONTEXT, "cleanup", 0))[1]["deleted_count"] == 0
        assert (await commands.cancel(CONTEXT, "cancel", identifier))[0] == 202
        assert (await commands.get(identifier))["status"] == "cancelled"
        assert not await runner.run_once()
        assert film.read_bytes() == ORIGINAL
    finally:
        await db.close()


async def test_converter_http_uses_legacy_request_fields_and_playback_parameters(setup):
    import httpx
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_media_strm_conversion import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "tester"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://converter.test") as client:
        response = await client.post(
            "/api/media/strm-conversion/previews",
            json={
                "url": "http://media.test:8091/play?old=1&old=2#fragment",
                "param_mappings": [{"old_name": "old", "new_name": "new"}],
                "url_replace": {"protocol": "https", "host": "target.test", "port": "", "path": "/emby"},
            },
        )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["converted_url"] == "https://target.test:8091/emby?new=1"


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.parametrize("replaced", [False, True])
async def test_reopen_recovers_interrupted_dispatch_without_touching_other_files(setup, monkeypatch, cancel, replaced):
    from hashlib import sha256

    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.strm import conversion

    path, root = setup
    first, second = root / "a.strm", root / "b.strm"
    for file in (first, second):
        file.write_bytes(ORIGINAL)

    class SimulatedExit(BaseException):
        pass

    db, commands, _ = await make_runtime(path, root)
    try:
        _, task = await commands.create(CONTEXT, "convert", request(root))
        task_id = task["task_id"]
        claim = await commands.jobs.claim("crashed-worker", commands.jobs.clock(), 1_000)
        execution = JobExecution(claim, await commands.jobs.execution_details(claim), commands.jobs, CONTEXT, "test-span")
        original_apply = conversion.apply_file

        def exit_during_dispatch(*args, **kwargs):
            if replaced:
                original_apply(*args, **kwargs)
            raise SimulatedExit

        with monkeypatch.context() as patch:
            patch.setattr(conversion, "apply_file", exit_during_dispatch)
            with pytest.raises(SimulatedExit):
                await commands.handle(execution)
        assert first.read_bytes() == (OUTPUT if replaced else ORIGINAL)
        assert second.read_bytes() == ORIGINAL
        temp_name = ".strm-convert-" + sha256(f"{task_id}:convert:0".encode()).hexdigest()[:32]
        leftover = root / (temp_name + ".private")
        leftover.mkdir(mode=0o700)
        if not replaced:
            (leftover / temp_name).write_bytes(OUTPUT)
        if cancel:
            await commands.cancel(CONTEXT, "abort", task_id)
    finally:
        await db.close()

    db, commands, runner = await make_runtime(path, root)
    try:
        now = claim.lease_until_ms + 1
        commands.jobs.clock = runner._clock = lambda: now
        assert await commands.jobs.recover_expired(now) == 1
        assert await runner.run_once(now)
        if not cancel:
            assert await runner.run_once(now)
        progress = await commands.get(task_id)
        assert progress["status"] == ("cancelled" if cancel else "succeeded")
        assert first.read_bytes() == (OUTPUT if replaced or not cancel else ORIGINAL)
        assert second.read_bytes() == (ORIGINAL if cancel else OUTPUT)
        assert progress["result"]["converted"] == (int(replaced) if cancel else 2)
        assert len([file for file in root.iterdir()]) == 2
    finally:
        await db.close()


async def test_converter_refuses_pending_managed_artifact(setup):
    import json

    from services.media_workflows.strm.paths import path_key

    path, root = setup
    film = root / "film.strm"
    film.write_bytes(ORIGINAL)
    db, commands, runner = await make_runtime(path, root)
    try:
        _, task = await commands.create(CONTEXT, "convert", request(root))
        task_id = task["task_id"]
        async with db.transaction() as tx:
            await tx.execute("INSERT INTO mw_job_steps(job_id,step_key,ordinal,state,updated_at_ms) VALUES (?,?,0,'pending',0)", (task_id, "managed-fixture"))
            await commands.receipts.prepare_in(tx, "pending-managed", task_id, "managed-fixture", "write_strm", {"path_key": path_key(film)}, "fixture")
        assert await runner.run_once()
        task = await commands.get(task_id)
        assert (task["status"], task["result"]["failed"]) == ("failed", 1)
        assert film.read_bytes() == ORIGINAL
        receipt = await commands.receipts.get(f"{task_id}:convert:0")
        assert receipt["receipt"] == {"error_code": "STRM_MANAGED_ARTIFACT"}
        assert task["result"]["errors"] == [{"path": film.name, "code": "STRM_MANAGED_ARTIFACT"}]
        assert json.loads((await db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (task_id,)))[0])["manifest"][0]["path"] == film.name
    finally:
        await db.close()


async def test_mounted_http_converter_lists_samples_runs_cancels_and_clears_terminal_tasks(setup):
    import httpx

    from tests.media_workflows_support import build_test_app

    path, root = setup
    film = root / "film.strm"
    film.write_bytes(ORIGINAL)
    app = build_test_app(path, enabled=True, allowed_roots=[root])
    prefix = "/api/media/strm-conversion"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://convert.test") as client,
    ):
        runtime = app.state.media_workflows

        async def get(route, **params):
            response = await client.get(prefix + route, params=params)
            assert response.status_code == 200, response.text
            return response.json()["data"]

        async def create(key):
            response = await client.post(prefix + "/tasks", json=request(root), headers={"Idempotency-Key": key})
            assert response.status_code == 202, response.text
            return response.json()["data"]

        assert (await get("/directories"))["directories"] == [{"name": root.name, "path": str(root)}]
        assert (await get("/samples", directory=str(root)))["params"] == {"old": "1"}
        cancelled = await create("cancelled")
        running = await create("finished")
        response = await client.post(prefix + "/tasks/" + cancelled["task_id"] + "/cancel", headers={"Idempotency-Key": "cancel"})
        assert response.status_code == 202 and response.json()["data"]["status"] == "cancelled"
        assert await runtime.run_once(runtime.jobs.clock())
        result = await get("/tasks/" + running["task_id"])
        assert (result["status"], result["progress"], result["processed_files"]) == ("succeeded", 100, 1)
        assert result["result"]["converted"] == 1 and film.read_bytes() == OUTPUT
        assert {item["task_id"] for item in (await get("/tasks"))["items"]} == {cancelled["task_id"], running["task_id"]}
        response = await client.post(prefix + "/tasks/cleanup", json={"max_age_hours": 0}, headers={"Idempotency-Key": "cleanup"})
        assert response.status_code == 200 and response.json()["data"] == {"deleted_count": 2}
        assert (await get("/tasks"))["items"] == []
        assert film.read_bytes() == OUTPUT
