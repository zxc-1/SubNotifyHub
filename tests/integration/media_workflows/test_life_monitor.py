from dataclasses import replace

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

CTX = CommandContext("admin:test", "admin_api", "request", "trace", "test")
pytestmark = pytest.mark.asyncio


async def test_life_monitor_preserves_debounced_events_across_reopen_and_syncs_every_group(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    calls = []
    events = []
    fail = False

    class DriveWithLifeFeed(FakeDrive):
        async def life_list(self, binding_id, payload):
            assert binding_id == binding
            calls.append(payload["start_time"])
            if fail:
                raise MediaWorkflowError("UPSTREAM_ERROR", "fixture failure")
            groups = [
                {
                    "behavior_type": behavior,
                    "items": [{"update_time": seconds, "id": event_id, "file_id": file_id, "parent_id": parent_id}],
                }
                for seconds, event_id, behavior, file_id, parent_id in events
            ]
            return {"data": {"count": len(groups), "list": groups}}

    drive = DriveWithLifeFeed()

    def new_app():
        return build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])

    app = new_app()
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        drive.add(CloudEntry(binding, "10", "0", "Watch", True, 0, None, None, None))
        drive.add(CloudEntry(binding, "20", "0", "Outside", True, 0, None, None, None))
        drive.add(CloudEntry(binding, "11", "10", "Film.mkv", False, 100, "a" * 40, None, None))
        task_ids = []
        for name in ("one", "two"):
            _, task = await runtime.strm_tasks.save(
                CTX,
                name,
                {
                    "name": name,
                    "binding_id": binding,
                    "base_url": "http://test",
                    "path_mappings": [{"mapping_id": name, "cloud_root_id": "10", "output_root": str(tmp_path / name)}],
                    "postprocess": {"notify": True, "emby_refresh": True},
                },
            )
            task_ids.append(task["task_id"])
        now = runtime.jobs.clock()
        monitor = runtime.life_monitor
        assert (await monitor.status())["config"] == {
            "enabled": False,
            "binding_ids": [],
            "watch_dirs": {},
            "debounce_seconds": 60,
            "poll_seconds": 20,
        }
        assert await monitor.tick(now) == 0
        assert not calls
        await monitor.configure(CTX, "enable", 1, {"enabled": True, "binding_ids": [binding], "watch_dirs": {binding: ["10"]}})
        assert await monitor.tick(now) == 0
        first_cursor = (now // 1000, 0)
        assert calls == [first_cursor[0]]
        now += 20_000
        fail = True
        assert await monitor.tick(now) == 0
        assert (await monitor.status())["accounts"][0]["error_code"] == "UPSTREAM_ERROR"
        fail = False
        events[:] = [(now // 1000, 1, 1, "11", "20"), (now // 1000, 2, 20, "11", "10")]
        now += 20_000
        assert await monitor.tick(now) == 0
        assert calls[-1] == first_cursor[0]
        assert (await monitor.status())["accounts"][0]["cursor"] == {"time": events[-1][0], "id": 2}
        assert (await monitor.status())["accounts"][0]["pending_count"] == 1

    app = new_app()
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        monitor = runtime.life_monitor
        events.clear()
        assert await monitor.tick(now + 59_999) == 0
        assert await monitor.tick(now + 60_000) == 2
        rows = await runtime.db.fetchall("SELECT * FROM mw_jobs WHERE kind='strm.task' ORDER BY subject_ref")
        assert {row["subject_ref"] for row in rows} == set(task_ids)
        assert len(rows) == 2
        assert (await monitor.status())["accounts"][0]["pending_count"] == 1
        assert await monitor.tick(now + 61_000) == 0
        clock = [now + 61_000]
        for row in rows:
            job = await advance_job(runtime.runner, runtime.jobs, row["job_id"], now=clock)
            assert job["state"] == "succeeded" and job["result"]["changed"] == 1, job
        await monitor.tick(clock[0])
        assert (await monitor.status())["accounts"][0]["pending_count"] == 0
        assert (tmp_path / "one" / "Film.strm").is_file() and (tmp_path / "two" / "Film.strm").is_file()
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox WHERE kind IN ('notify','emby.refresh')"))[0] == 4

        clock[0] += 20_000
        events[:] = [(clock[0] // 1000, 3, 22, "11", "10")]
        await monitor.tick(clock[0])
        clock[0] += 60_000
        assert await monitor.tick(clock[0]) == 2
        queued = await runtime.db.fetchall("SELECT job_id FROM mw_jobs WHERE kind='strm.task' AND state='queued'")
        for row in queued:
            job = await advance_job(runtime.runner, runtime.jobs, row["job_id"], now=clock)
            assert job["state"] == "succeeded" and job["result"]["changed"] == 0, job
        assert (tmp_path / "one" / "Film.strm").is_file() and (tmp_path / "two" / "Film.strm").is_file()
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox WHERE kind IN ('notify','emby.refresh')"))[0] == 4

        clock[0] += 20_000
        film = drive.entries.pop((binding, "11"))
        drive.add(replace(film, file_id="21", name="Unrelated.mkv", parent_id="20"))
        events[:] = [(clock[0] // 1000, 4, 22, "11", "10"), (clock[0] // 1000, 5, 6, "21", "10")]
        await monitor.tick(clock[0])
        clock[0] += 60_000
        assert await monitor.tick(clock[0]) == 2
        queued = await runtime.db.fetchall("SELECT job_id FROM mw_jobs WHERE kind='strm.task' AND state='queued'")
        for row in queued:
            job = await advance_job(runtime.runner, runtime.jobs, row["job_id"], now=clock)
            assert job["state"] == "succeeded" and job["result"]["changed"] == 1, job
        assert not (tmp_path / "one" / "Film.strm").exists() and not (tmp_path / "two" / "Film.strm").exists()
        assert not any(call[0] == "delete" for call in drive.calls)


async def test_115_life_event_source_uses_bound_cursor_and_rejects_malformed_rows():
    from integrations.media_workflows.life_events import LifeEvent, Pan115LifeEvents

    calls = []

    async def wire(binding_id, payload):
        calls.append((binding_id, payload))
        return {
            "data": {
                "count": 2,
                "list": [
                    {
                        "behavior_type": 6,
                        "items": [
                            {"id": "7", "update_time": "20", "file_id": "23", "parent_id": "6"},
                            {"id": "8", "update_time": "20", "file_id": "24", "parent_id": "6"},
                        ],
                    }
                ],
            }
        }

    source = Pan115LifeEvents(wire)
    assert await source("bound", (20, 7)) == [LifeEvent(20, 8, 6, "24", "6")]
    assert calls[0][0] == "bound"
    assert calls[0][1]["start_time"] == 20 and calls[0][1]["show_type"] == 0

    async def bad_wire(binding_id, payload):
        return {"data": {"list": [{"id": "invalid"}]}}

    with pytest.raises(MediaWorkflowError, match="115"):
        await Pan115LifeEvents(bad_wire)("bound", (20, 7))


async def test_life_monitor_admin_controls(tmp_path):
    path = tmp_path / "monitor.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        route = "/api/media/life-monitor"
        body = (await client.get(route)).json()["data"]
        assert body["revision"] == 1 and not body["config"]["enabled"]
        steps = (("PATCH", "", {"enabled": True}, True), ("POST", "/restart", {}, True), ("PATCH", "", {"enabled": False}, False))
        for revision, (method, path, change, enabled) in enumerate(steps, 1):
            response = await client.request(
                method, route + path, json={"expected_revision": revision, **change}, headers={"Idempotency-Key": f"step-{revision}"}
            )
            assert response.status_code == 200, response.text
            body = response.json()["data"]
            assert body["revision"] == revision + 1 and body["config"]["enabled"] is enabled
        for retired in ("start", "stop"):
            assert (await client.post(f"{route}/{retired}", json={"expected_revision": 4}, headers={"Idempotency-Key": retired})).status_code == 404
        response = await client.patch(route, json={"expected_revision": 4, "debounce_seconds": 30}, headers={"Idempotency-Key": "patch"})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["config"]["debounce_seconds"] == 30
