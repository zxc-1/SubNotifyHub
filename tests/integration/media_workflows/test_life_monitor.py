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


async def test_115_life_events_are_read_by_event_name_and_truncated_groups_are_completed(monkeypatch):
    from integrations.media_workflows import life_events
    from integrations.media_workflows.life_events import LifeEvent, Pan115LifeEvents

    monkeypatch.setattr(life_events, "time", lambda: 30.5)
    details = []

    def row(event_id, seconds, file_id=None, parent_id=None):
        return {"id": str(event_id), "update_time": str(seconds), "file_id": file_id, "parent_id": parent_id}

    async def life_list(binding_id, payload):
        assert payload["end_time"] == 30
        groups = [
            # A login or other entry without items is not a file operation.
            {"behavior_type": "account_security", "update_time": 29},
            {"behavior_type": "publish_record", "date": "2026-12-06", "total": 1, "items": [row(14, 28)]},
            {"behavior_type": "move_file", "date": "2026-12-06", "total": 1, "items": [row(9, 21, "31", "6")]},
            # 115 lists only the first items of a large group; the rest are read from the behavior detail.
            {"behavior_type": "receive_files", "date": "2026-12-06", "total": 4, "items": [row(10, 22, "41", "7")]},
            {"behavior_type": "browse_video", "date": "2026-12-06", "total": 1, "items": [row(11, 23, "51")]},
        ]
        return {"data": {"count": len(groups), "list": groups}}

    async def behavior_detail(binding_id, payload):
        details.append((binding_id, dict(payload)))
        pages = {
            0: [row(15, 31, "44", "7"), row(13, 22, "43", "7"), row(12, 22, "42", "7")],
            3: [row(10, 22, "41", "7"), row(5, 19, "40", "7"), row(4, 18, "39", "7")],
        }
        return {"data": {"list": pages[payload["offset"]], "next_page": 1}}

    events = await Pan115LifeEvents(life_list, behavior_detail, detail_page_size=3)("bound", (20, 7))
    assert events == [
        LifeEvent(21, 9, 6, "31", "6"),
        LifeEvent(22, 10, 14, "41", "7"),
        LifeEvent(22, 12, 14, "42", "7"),
        LifeEvent(22, 13, 14, "43", "7"),
        LifeEvent(23, 11, 8, None, None),
    ]
    # Detail pages stop at the first event older than the cursor; one newer than this poll is left to the next poll.
    assert details == [
        ("bound", {"type": "receive_files", "date": "2026-12-06", "limit": 3, "offset": 0}),
        ("bound", {"type": "receive_files", "date": "2026-12-06", "limit": 3, "offset": 3}),
    ]


async def test_life_monitor_queues_files_that_115_lists_only_in_the_behavior_detail(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    feed = []

    class DriveWithLifeFeed(FakeDrive):
        async def life_list(self, binding_id, payload):
            return {"data": {"count": len(feed), "list": feed}}

        async def life_behavior_detail(self, binding_id, payload):
            assert (payload["type"], payload["offset"]) == ("move_file", 0)
            return {"data": {"list": [moved("2", "12"), moved("1", "11")], "next_page": 0}}

    def moved(event_id, file_id):
        return {"id": event_id, "update_time": seconds, "file_id": file_id, "parent_id": "10"}

    drive = DriveWithLifeFeed()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        monitor = runtime.life_monitor
        now = runtime.jobs.clock()
        await monitor.configure(CTX, "enable", 1, {"enabled": True, "binding_ids": [binding], "watch_dirs": {binding: ["10"]}})
        assert await monitor.tick(now) == 0
        seconds = now // 1000
        feed[:] = [{"behavior_type": "move_file", "date": "2026-12-06", "total": 2, "items": [moved("1", "11")]}]
        assert await monitor.tick(now + 20_000) == 0
        rows = await runtime.db.fetchall("SELECT file_id,behavior_type FROM mw_life_monitor_pending ORDER BY file_id")
        assert [tuple(row) for row in rows] == [("11", 6), ("12", 6)]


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
