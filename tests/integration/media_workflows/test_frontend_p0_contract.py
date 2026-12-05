"""Frontend P0 contract: live event cursors, list cursors, job names, state filters, capabilities and cursor pages."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import get_args, get_type_hints

import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.dedup.models.scan import ScanTaskStatus
from services.dedup.stores.task_store import TaskStore
from services.media_workflows.jobs.display import job_display
from services.media_workflows.jobs.event_stream import stream_events
from services.media_workflows.jobs.registry import JOB_KINDS
from services.media_workflows.jobs.task_center import ENGINE_STATES, DedupTaskCenter, RapidTaskCenter
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows import test_automations as automations
from tests.integration.media_workflows.test_task_center_idempotency import media_db_path, task_client
from tests.integration.media_workflows.test_telegram_command_tasks import ROOT as COMMANDS
from tests.integration.media_workflows.test_telegram_command_tasks import create_task
from tests.media_workflows_support import build_test_app
from tests.unit.netdisk_rapid.test_task_service_lifecycle import service as rapid_service

automation_fixture = automations.automation_fixture
rapid_db = media_db_path
pytestmark = pytest.mark.asyncio
FEATURE_KEYS = {"available", "reason", "actions"}
# The task-center dispatcher's own queries; one unknown state name empties a whole column (422).
DISPATCHER_QUERIES = (
    {"view": "created", "state": "waiting_review,failed,partial_success"},
    {"view": "created", "state": "running,waiting_external,reconciling,cancel_requested"},
    {"view": "queue"},
    {"view": "delayed"},
)


async def _append(runtime, count=1):
    context = CommandContext("admin:test", "admin_api", "req", "trace", runtime.backend_instance_id)
    async with runtime.db.transaction() as tx:
        return [await runtime.events.append_in(tx, "log.recorded", context=context, owner_key="library:default", payload={"n": n}) for n in range(count)]


async def _create_job(runtime, key):
    context = CommandContext("admin:test", "admin_api", key, "trace", runtime.backend_instance_id)
    return (await runtime.jobs.create(JobCommand("library.scan", key, key, {}, 1, "library:default", context))).job_id


async def _finished_job(runtime, key, state):
    job_id = await _create_job(runtime, key)
    claim = await runtime.jobs.claim("worker-" + key, runtime.jobs.clock(), 60_000)
    assert claim.job_id == job_id
    await runtime.jobs.finish(claim, state, {"error_code": "SCAN_FAILED"} if state == "failed" else {})
    return job_id


@asynccontextmanager
async def _client(tmp_path, **options):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, **options)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        client.runtime = app.state.media_workflows
        yield client


async def test_event_stream_without_a_cursor_starts_at_the_current_tail(media_client, monkeypatch):
    runtime, captured = media_client.runtime, []
    old = await _append(runtime, 2)

    async def stream(events, *, after_event_id, filters, authorized):
        captured.append(after_event_id)
        yield ": captured\n\n"

    monkeypatch.setattr("admin.routes_media_jobs.stream_events", stream)
    assert (await media_client.get("/api/media/events")).status_code == 200
    assert captured[-1] == old[-1]["event_id"], "a first connection must not replay retained events"
    assert (await media_client.get("/api/media/events", params={"after_event_id": old[0]["event_id"]})).status_code == 200
    assert captured[-1] == old[0]["event_id"]
    await runtime.db.execute("UPDATE mw_runtime_control SET events_pruned_through_id=?", (old[-1]["event_id"] + 5,))
    assert (await media_client.get("/api/media/events")).status_code == 200
    assert captured[-1] == old[-1]["event_id"] + 5, "the tail never falls behind the retention watermark"


async def test_list_responses_publish_the_event_cursor_read_before_the_list(media_client):
    runtime = media_client.runtime
    last = (await _append(runtime))[-1]["event_id"]
    paths = ("jobs", "subscriptions", "deliveries", "task-center", "health")
    for path in ("/api/media/" + name for name in paths):
        response = await media_client.get(path)
        assert response.status_code == 200, (path, response.text)
        assert response.json()["data"]["event_cursor"] == last, path

    listing = runtime.jobs.list

    async def list_while_an_event_commits(**kwargs):
        page = await listing(**kwargs)
        await _append(runtime)
        return page

    runtime.jobs.list = list_while_an_event_commits
    assert (await media_client.get("/api/media/jobs")).json()["data"]["event_cursor"] == last


async def test_every_job_kind_has_a_chinese_display_name():
    for kind in sorted(JOB_KINDS):
        name = job_display(kind, {})["task_name"]
        assert name != kind and any("一" <= char <= "鿿" for char in name), kind
    assert job_display("strm.repair", {})["task_name"] == "STRM 修复"
    assert job_display("maintenance.run", {"definition": {"kind": "cloud_recycle_bin_clear"}})["task_name"] == "清空网盘回收站"
    assert job_display("maintenance.run", {"definition": {"kind": "library_poster_refresh", "name": "海报"}})["task_name"] == "海报"


async def test_job_and_task_center_state_filters_accept_several_states(media_client):
    runtime = media_client.runtime
    failed = await _finished_job(runtime, "failed", "failed")
    await _finished_job(runtime, "done", "succeeded")
    queued = await _create_job(runtime, "queued")
    jobs = (await media_client.get("/api/media/jobs", params={"state": "queued,failed"})).json()["data"]["items"]
    assert {job["job_id"] for job in jobs} == {queued, failed}
    tasks = (await media_client.get("/api/media/task-center/media", params={"state": "queued, failed"})).json()["data"]["items"]
    assert {task["task_id"] for task in tasks} == {queued, failed}
    summary = (await media_client.get("/api/media/task-center", params={"state": "failed,queued"})).json()["data"]
    assert {task["task_id"] for task in summary["media"]["items"]} == {queued, failed}
    for path in ("/api/media/jobs", "/api/media/task-center/media", "/api/media/task-center"):
        for state in ("queued,unknown", ",", ""):
            rejected = await media_client.get(path, params={"state": state})
            assert rejected.status_code == 422, (path, state, rejected.text)


async def test_engine_and_summary_state_filters_use_each_engine_vocabulary(media_client):
    store = TaskStore()
    pending, done, running = await store.create_task(), await store.create_task(), await store.create_task()
    for task in (done, running):
        await store.start_task(task.task_id)
    await store.complete_task(done.task_id, 0, 0, 0)
    media_client.runtime.task_center.engines["dedup"] = DedupTaskCenter(None, store)
    page = (await media_client.get("/api/media/task-center/dedup", params={"state": "completed,pending"})).json()["data"]
    assert {task["task_id"] for task in page["items"]} == {pending.task_id, done.task_id}
    assert (await media_client.get("/api/media/task-center/dedup", params={"state": "queued"})).status_code == 422
    summary = (await media_client.get("/api/media/task-center", params={"state": "running,waiting_retry"})).json()["data"]
    assert [task["task_id"] for task in summary["dedup"]["items"]] == [running.task_id]
    assert summary["media"]["available"] and summary["media"]["items"] == []
    paused_only = (await media_client.get("/api/media/task-center", params={"state": "paused"})).json()["data"]
    assert paused_only["media"] == {"available": True, "items": [], "next_cursor": None, "total": None, "pagination": "cursor"}
    assert (await media_client.get("/api/media/task-center", params={"state": "bogus"})).status_code == 422


async def test_task_center_repeats_the_dedup_state_names():
    assert ENGINE_STATES["dedup"] == frozenset(get_args(get_type_hints(ScanTaskStatus)["status"]))


async def test_capabilities_list_every_frontend_feature(media_client):
    features = (await media_client.get("/api/media/capabilities")).json()["data"]["features"]
    for name in ("automations", "maintenance", "life_events", "strm_conversion", "share_playback"):
        assert set(features[name]) == FEATURE_KEYS, name
    assert features["automations"]["available"] and features["maintenance"]["available"]
    assert features["life_events"]["reason"] == features["share_playback"]["reason"] == "CREDENTIAL_UNAVAILABLE"
    assert features["strm_conversion"]["reason"] == "PATH_OUTSIDE_ALLOWED_ROOT"
    assert features["notifications"] == {
        "available": False,
        "reason": "NOTIFICATION_DRY_RUN",
        "actions": [],
        "tracked_channels": [],
        "unsupported_channels": [],
        "supports_images": False,
    }


async def test_capabilities_report_configured_features_and_tracked_channels(tmp_path):
    async with _client(tmp_path, allowed_roots=[tmp_path]) as client:
        runtime = client.runtime
        await runtime.library.confirm_binding(None, "principal", "test:account")
        settings = runtime.settings
        settings.NOTIFIER_DRY_RUN, settings.NOTIFIER_TYPES, settings.TG_BOT_TOKEN, settings.TG_CHAT_ID = False, "telegram,bark", "fixture-token", "-1001"
        features = (await client.get("/api/media/capabilities")).json()["data"]["features"]
        for name in ("life_events", "strm_conversion", "share_playback"):
            assert features[name]["available"] and features[name]["reason"] is None, (name, features[name])
        notifications = features["notifications"]
        assert notifications["available"] and notifications["actions"] == ["test"]
        assert (notifications["tracked_channels"], notifications["unsupported_channels"]) == (["telegram"], ["bark"])
        settings.TG_BOT_TOKEN = ""
        unconfigured = (await client.get("/api/media/capabilities")).json()["data"]["features"]["notifications"]
        assert unconfigured["reason"] == "CREDENTIAL_UNAVAILABLE" and unconfigured["tracked_channels"] == []


async def test_command_task_lists_page_by_cursor_with_iso_times(media_client):
    created = [await create_task(media_client, key=f"create-{n}", name=f"Task {n}", enabled=True) for n in range(3)]
    assert "next_run_at_ms" not in created[0]
    datetime.fromisoformat(created[0]["next_run_at"])
    first = (await media_client.get(COMMANDS, params={"limit": 2})).json()["data"]
    assert first["total"] == 3 and len(first["items"]) == 2 and first["next_cursor"] and "next_offset" not in first
    second = (await media_client.get(COMMANDS, params={"limit": 2, "cursor": first["next_cursor"]})).json()["data"]
    assert [item["task_id"] for item in first["items"] + second["items"]] == sorted(task["task_id"] for task in created)
    assert second["next_cursor"] is None
    for broken in ("not-a-cursor", "W10"):
        assert (await media_client.get(COMMANDS, params={"cursor": broken})).status_code == 422
    history = (await media_client.get(f"{COMMANDS}/{created[0]['task_id']}/history", params={"limit": 1})).json()["data"]
    assert history == {"items": [], "next_cursor": None, "total": 0}


async def test_automation_task_lists_page_by_cursor_with_iso_times(automation_fixture):
    reopen, drive, _, _ = automation_fixture
    async with reopen() as (client, _runtime, binding):
        for path in ("from", "to"):
            drive.add(CloudEntry(binding, path, "0", path, True, 0, None, None, None))
        body = {"kind": "organize", "enabled": True, "cron": "* * * * *", "target": {"binding_id": binding, "root_id": "to"}, "sources": [{"root_id": "from"}]}
        created = [await automations.request(client, "POST", "", {**body, "name": f"Task {n}"}, f"create-{n}", 201) for n in range(3)]
        assert "next_run_at_ms" not in created[0]
        datetime.fromisoformat(created[0]["next_run_at"])
        first = (await client.get(automations.API, params={"limit": 2})).json()["data"]
        assert first["total"] == 3 and len(first["items"]) == 2 and first["next_cursor"] and "next_offset" not in first
        second = (await client.get(automations.API, params={"limit": 2, "cursor": first["next_cursor"]})).json()["data"]
        assert [item["task_id"] for item in first["items"] + second["items"]] == sorted(task["task_id"] for task in created)
        assert second["next_cursor"] is None
        other_filter = await client.get(automations.API, params={"kind": "auto_save", "cursor": first["next_cursor"]})
        assert other_filter.status_code == 422, "a cursor is bound to the filter that produced it"


async def test_dispatcher_queries_are_accepted_as_the_frontend_sends_them(media_client):
    await _finished_job(media_client.runtime, "review", "failed")
    for params in DISPATCHER_QUERIES:
        response = await media_client.get("/api/media/jobs", params=params)
        assert response.status_code == 200, (params, response.text)
        page = response.json()["data"]
        assert isinstance(page["items"], list) and type(page["event_cursor"]) is int, params
    review = (await media_client.get("/api/media/jobs", params=DISPATCHER_QUERIES[0])).json()["data"]["items"]
    assert [job["state"] for job in review] == ["failed"]


async def _frames(runtime, after_event_id, *, until):
    """SSE frames as the browser parses them, read until a frame of event type ``until`` arrives."""

    async def authorized():
        return True

    frames = []
    stream = stream_events(runtime.events, after_event_id=after_event_id, filters={}, authorized=authorized, poll_seconds=0.01)
    async with asyncio.timeout(10):
        async for chunk in stream:
            if chunk.startswith("id: "):
                frames.append(json.loads(chunk.split("data: ", 1)[1]))
                if frames[-1]["event_type"] == until:
                    break
    await stream.aclose()
    return frames


async def test_event_frames_keep_the_fields_the_frontend_reads(media_client):
    runtime = media_client.runtime
    start = await runtime.events.latest_id()
    job_id = await _create_job(runtime, "frames")
    revision = (await media_client.get(f"/api/media/jobs/{job_id}")).json()["data"]["revision"]
    moved = await media_client.patch(
        f"/api/media/jobs/{job_id}/priority", json={"expected_revision": revision, "priority": 70}, headers={"Idempotency-Key": "frames-priority"}
    )
    assert moved.status_code == 200, moved.text
    claim = await runtime.jobs.claim("worker-frames", runtime.jobs.clock(), 60_000)
    await runtime.jobs.checkpoint(claim, "scan", {"processed": 3, "total": 10, "unit": "files"})
    await runtime.jobs.finish(claim, "succeeded", {})
    queue_revision = (await media_client.get("/api/media/health")).json()["data"]["queue_revision"]
    paused = await media_client.patch(
        "/api/media/queue", json={"expected_revision": queue_revision, "paused": True}, headers={"Idempotency-Key": "frames-queue"}
    )
    assert paused.status_code == 200, paused.text

    frames = await _frames(runtime, start, until="queue.updated")
    for frame in frames:
        assert type(frame["event_id"]) is int and isinstance(frame["event_type"], str), frame
        assert "job_id" in frame and datetime.fromisoformat(frame["created_at"]), frame
    jobs = [frame for frame in frames if frame["job_id"] == job_id]
    assert {frame["event_type"] for frame in jobs} == {"job.created", "job.updated", "job.finished"}
    for frame in jobs:
        assert type(frame["payload"]["revision"]) is int and isinstance(frame["payload"]["state"], str), frame
    assert [frame["payload"]["state"] for frame in jobs if frame["event_type"] == "job.created"] == ["queued"]
    assert [frame["payload"]["priority"] for frame in jobs if "priority" in frame["payload"]] == [70]
    progress = [frame["payload"]["progress"] for frame in jobs if "progress" in frame["payload"]]
    assert progress == [{"phase": "scan", "label": "扫描目录", "processed": 3, "total": 10, "unit": "files"}]
    assert [frame["payload"]["state"] for frame in jobs if frame["event_type"] == "job.finished"] == ["succeeded"]
    queue = frames[-1]["payload"]
    assert (queue["queue_paused"], queue["scheduler_paused"], type(queue["revision"])) == (True, False, int)


async def test_rapid_task_center_items_name_the_file_without_the_share_link(rapid_db):
    service, _, _ = await rapid_service()
    named = (await service.submit_openlist_path(path="/电影/Film.2024.2160p.mkv", target_cid="0", target_type="115_normal")).task_id
    shared = (await service.submit_share(raw_url="https://115.com/s/swn123", password="pw", target_cid="0", target_type="115_normal")).task_id
    async with task_client(rapid_db, "rapid", RapidTaskCenter(service)) as client:
        engine = (await client.get("/api/media/task-center/rapid")).json()["data"]["items"]
        summary = (await client.get("/api/media/task-center")).json()["data"]["rapid"]["items"]
    for items in (engine, summary):
        # A share task records only its link; the share code and access code never become a display name.
        assert {item["task_id"]: item["display_name"] for item in items} == {named: "Film.2024.2160p.mkv", shared: None}


async def _kind_job(runtime, kind, key, payload=None):
    context = CommandContext("admin:test", "admin_api", key, "trace", runtime.backend_instance_id)
    return (await runtime.jobs.create(JobCommand(kind, key, key, payload or {}, 1, "library:default", context))).job_id


async def _claimed(runtime, job_id, key):
    claim = await runtime.jobs.claim("worker-" + key, runtime.jobs.clock(), 60_000)
    assert claim.job_id == job_id
    return claim


async def test_job_lists_carry_the_progress_the_detail_shows(media_client):
    runtime = media_client.runtime
    running = await _kind_job(runtime, "library.scan", "progress-running")
    claim = await _claimed(runtime, running, "progress-running")
    await runtime.jobs.checkpoint(claim, "scan", {"processed": 4, "total": 9, "unit": "files"})
    delayed = await _kind_job(runtime, "maintenance.run", "progress-delayed")
    retry = await _claimed(runtime, delayed, "progress-delayed")
    await runtime.jobs.checkpoint(retry, "maintenance_targets", {"processed": 1, "total": 2, "unit": "targets"})
    await runtime.jobs.transition(retry, "waiting_retry", {}, available_at_ms=runtime.jobs.clock() + 3_600_000, expected_state="running")
    queued = await _kind_job(runtime, "telegram.command", "progress-queued")
    shown = {}
    for job_id in (running, delayed, queued):
        shown[job_id] = (await media_client.get(f"/api/media/jobs/{job_id}")).json()["data"]["progress"]
    assert shown[running] == {"phase": "scan", "label": "扫描目录", "processed": 4, "total": 9, "unit": "files"} and shown[queued] is None
    for view, expected in (("created", {running, delayed, queued}), ("queue", {queued}), ("delayed", {delayed})):
        items = (await media_client.get("/api/media/jobs", params={"view": view})).json()["data"]["items"]
        assert {job["job_id"]: job["progress"] for job in items} == {job_id: shown[job_id] for job_id in expected}, view
    tasks = (await media_client.get("/api/media/task-center/media")).json()["data"]["items"]
    assert {task["task_id"]: task["progress"] for task in tasks} == shown


async def _history_job(runtime, key, kind, payload=None, state="succeeded"):
    job_id = await _kind_job(runtime, kind, key, payload)
    claim = await _claimed(runtime, job_id, key)
    await runtime.jobs.finish(claim, state, {"error_code": "FIXTURE_FAILED"} if state == "failed" else {})
    return job_id


async def test_history_search_matches_task_names_and_exact_job_ids(media_client):
    runtime = media_client.runtime
    poster = await _history_job(runtime, "history-poster", "maintenance.run", {"definition": {"kind": "library_poster_refresh", "name": "Poster Refresh"}})
    night = await _history_job(
        runtime, "history-night", "maintenance.run", {"definition": {"kind": "cloud_recycle_bin_clear", "name": "Night POSTER sweep"}}, "failed"
    )
    scan = await _history_job(runtime, "history-scan", "library.scan")

    async def history(**params):
        response = await media_client.get("/api/media/jobs", params={"view": "history", **params})
        assert response.status_code == 200, (params, response.text)
        return response.json()["data"]

    assert {job["job_id"] for job in (await history(q="poster"))["items"]} == {poster, night}
    assert [job["job_id"] for job in (await history(q=scan))["items"]] == [scan]
    assert [job["job_id"] for job in (await history(q="poster", state="failed"))["items"]] == [night]
    assert {job["job_id"] for job in (await history(q="Poster", kind="maintenance.run", origin="admin_api"))["items"]} == {poster, night}
    assert (await history(q="poster", kind="library.scan"))["items"] == []
    first = await history(q="POSTER", limit=1)
    second = await history(q="POSTER", limit=1, cursor=first["next_cursor"])
    assert len(first["items"]) == len(second["items"]) == 1 and second["next_cursor"] is None
    assert {job["job_id"] for job in first["items"] + second["items"]} == {poster, night}
    moved = await media_client.get("/api/media/jobs", params={"view": "history", "q": "night", "limit": 1, "cursor": first["next_cursor"]})
    assert moved.status_code == 422, "a cursor is bound to the search that produced it"
    assert (await media_client.get("/api/media/jobs", params={"view": "queue", "q": "poster"})).status_code == 422
