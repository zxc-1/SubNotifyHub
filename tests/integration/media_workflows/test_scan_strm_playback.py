"""Exercise the mounted admin, STRM runner and playback routes."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from crawler import public_host_guard
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.strm import PlaybackTarget
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.strm.writer import ArtifactWriter
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
async def test_scan_write_restart_stream_and_relocate(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    output = tmp_path / "media"
    output.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    sent = []

    async def resolve_host(host, port):
        return ["8.8.8.8"]

    def upstream(request):
        sent.append((request.method, request.headers.get("range"), request.headers.get("user-agent")))
        headers = {"Content-Type": "video/mp4", "Content-Length": "4"}
        if request.headers.get("range") == "bytes=1-2":
            return httpx.Response(206, headers={**headers, "Content-Range": "bytes 1-2/4", "Content-Length": "2"}, stream=httpx.ByteStream(b"bc"))
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(b"" if request.method == "HEAD" else b"abcd"))

    monkeypatch.setattr(public_host_guard, "resolve_host", resolve_host)

    @asynccontextmanager
    async def session():
        app = build_test_app(path, enabled=True, drive_factory=lambda store: drive, allowed_roots=[output])
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
            runtime = app.state.media_workflows
            from integrations.media_workflows.playback_http import PlaybackHttp

            async with httpx.AsyncClient(transport=public_host_guard.PublicHostTransport(httpx.MockTransport(upstream))) as upstream_client:
                await runtime.playback.http.close()
                runtime.playback.http = PlaybackHttp(client=upstream_client)
                yield client, runtime

    async def post(client, route, key, body):
        response = await client.post("/api/media" + route, headers={"Idempotency-Key": key}, json=body)
        assert response.is_success, (response.status_code, response.text)
        return response.json()["data"]

    async def run_job(client, runtime, route, key, body):
        receipt = await post(client, route, key, body)
        assert await runtime.run_once(runtime.jobs.clock())
        job = await client.get("/api/media/jobs/" + receipt["job_id"])
        assert job.status_code == 200
        data = job.json()["data"]
        assert data["state"] == "succeeded", data
        return data

    async with session() as (client, runtime):
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        entry = CloudEntry(binding, "3", "1", "A.mkv", False, 4, None, "pick", None)
        for item in (CloudEntry(binding, "1", "0", "S01", True, 0, None, None, None), CloudEntry(binding, "2", "0", "S02", True, 0, None, None, None), entry):
            drive.add(item)
        drive.playback[binding, "3"] = PlaybackTarget("https://files.115.com/video", {"User-Agent": "TestPlayer"}, None, False, False)
        scan = {"binding_id": binding, "root_id": "0", "recursive": True}
        scanned = await run_job(client, runtime, "/scans", "scan", scan)
        assert scanned["effects"] == {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
        snapshot = scanned["result"]["snapshot_id"]
        profile = await post(
            client,
            "/strm-profiles",
            "profile",
            {
                "name": "TV",
                "output_root": str(output),
                "binding_id": binding,
                "cloud_root_id": "0",
                "play_mode": "proxy",
                "base_url": "https://media.test",
                "postprocess": {"emby_refresh": True, "notify": True},
            },
        )
        route = f"/strm-profiles/{profile['profile_id']}/runs"
        body = {"expected_revision": 1, "mode": "full", "snapshot_id": snapshot}
        generated = await run_job(client, runtime, route, "generate", body)
        assert generated["result"]["changed"] == 1
        effects = {"verified_files": 1, "committed_artifacts": 1, "unknown_operations": 0}
        assert generated["effects"] == effects
        pending = generated["postprocess"]
        assert set(pending) == {"emby_refresh", "notify"}
        assert all(len(items) == 1 and items[0]["state"] == "pending" for items in pending.values())
        url = (output / "S01/A.strm").read_text().strip()
        assert urlsplit(url).hostname == "media.test"
        result = await client.get(url, headers={"User-Agent": "TestPlayer"})
        assert (result.status_code, result.content) == (200, b"abcd")

    async with session() as (client, runtime):
        original = "/api/media/jobs/" + generated["job_id"]
        assert (await client.get(original)).json()["data"]["postprocess"] == pending
        unchanged = await run_job(client, runtime, route, "again", body)
        assert unchanged["result"]["changed"] == 0
        assert unchanged["effects"] == effects
        assert unchanged["postprocess"] == {"emby_refresh": [], "notify": []}
        assert (output / "S01/A.strm").read_text().strip() == url
        assert (await client.head(url, headers={"User-Agent": "TestPlayer"})).status_code == 200
        partial = await client.get(url, headers={"Range": "bytes=1-2", "User-Agent": "TestPlayer"})
        assert (partial.status_code, partial.content, partial.headers["content-range"]) == (206, b"bc", "bytes 1-2/4")
        assert sent == [("GET", None, "TestPlayer"), ("HEAD", None, "TestPlayer"), ("GET", "bytes=1-2", "TestPlayer")]
        drive.add(replace(entry, parent_id="2", name="B.mkv"))
        latest = await run_job(client, runtime, "/scans", "rescan", scan)
        assert (await run_job(client, runtime, route, "relocate", {**body, "snapshot_id": latest["result"]["snapshot_id"]}))["result"]["changed"] == 1
        assert not (output / "S01/A.strm").exists()
        assert (output / "S02/B.strm").read_text().strip() == url
        artifacts = (await client.get("/api/media/artifacts")).json()["data"]
        assert len(artifacts["items"]) == 1 and artifacts["items"][0]["relative_path"] == "S02/B.strm"
        assert (await runtime.db.fetchone("SELECT COUNT(*) FROM mw_job_events WHERE event_type='strm.changed'"))[0] == 2
        assert (await runtime.db.fetchone("SELECT COUNT(*) FROM mw_outbox"))[0] == 4
        notifications = (await client.get("/api/media/deliveries", params={"kind": "notify"})).json()["data"]["items"]
        assert len(notifications) == 2 and all(row["channels"] == ["dummy"] for row in notifications)
        for _ in range(4):
            assert await runtime.delivery.run_once(runtime.jobs.clock()) == 1
        notifications = (await client.get("/api/media/deliveries", params={"kind": "notify"})).json()["data"]["items"]
        assert all(row["state"] == "skipped" for row in notifications)
        finished = (await client.get(original)).json()["data"]
        assert finished["state"] == "succeeded"
        page = (await client.get("/api/media/jobs", params={"view": "history"})).json()["data"]["items"]
        assert finished["effects"] == next(job["effects"] for job in page if job["job_id"] == generated["job_id"]) == effects
        assert next(job["postprocess"] for job in page if job["job_id"] == generated["job_id"]) == finished["postprocess"]
        for kind, expected in (("emby_refresh", "failed"), ("notify", "skipped")):
            event_id = pending[kind][0]["event_id"]
            delivery = (await client.get("/api/media/deliveries/" + event_id)).json()["data"]
            assert delivery["state"] == expected and delivery["job_id"] == generated["job_id"]
            assert finished["postprocess"][kind] == [{k: delivery[k] for k in ("event_id", "revision", "state", "counts", "actions")}]


@pytest.mark.asyncio
async def test_concurrent_full_and_incremental_runs_write_and_notify_once(tmp_path, monkeypatch):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    output.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
    both_reserved = asyncio.Barrier(2)
    reservations = {}
    staged = []
    stage, write_stage = ArtifactWriter._stage, ArtifactWriter._write_stage

    async def synchronize_stage(writer, claim, root, pending, content):
        # Wait before _stage acquires its transaction. Both jobs have already reserved their write.
        reservations[claim.job_id] = pending["operation_key"]
        await both_reserved.wait()
        await stage(writer, claim, root, pending, content)

    def track_stage_write(writer, fd, name, content):
        staged.append(sha256(content).hexdigest())
        return write_stage(writer, fd, name, content)

    monkeypatch.setattr(ArtifactWriter, "_stage", synchronize_stage)
    monkeypatch.setattr(ArtifactWriter, "_write_stage", track_stage_write)

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows

        async def submit(route, key, body, *, status=202):
            response = await client.post("/api/media/" + route, headers={"Idempotency-Key": key}, json=body)
            assert response.status_code == status, response.text
            return response.json()["data"]

        async def read(route):
            response = await client.get("/api/media/" + route)
            assert response.status_code == 200, response.text
            return response.json()["data"]

        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "3", "0", "Film.mkv", False, 4, "a" * 40, None, None))
        scan = await submit("scans", "scan", {"binding_id": binding, "root_id": "0"})
        assert await runtime.run_once(runtime.jobs.clock())
        snapshot = (await read(f"jobs/{scan['job_id']}"))["result"]["snapshot_id"]
        profile = await submit(
            "strm-profiles",
            "profile",
            {
                "name": "Concurrent STRM",
                "output_root": str(output),
                "binding_id": binding,
                "cloud_root_id": "0",
                "base_url": "https://media.test",
                "postprocess": {"notify": True},
            },
            status=201,
        )
        route = f"strm-profiles/{profile['profile_id']}/runs"
        full = await submit(route, "full", {"expected_revision": profile["revision"], "mode": "full", "snapshot_id": snapshot})
        incremental = await submit(
            route,
            "incremental",
            {
                "expected_revision": profile["revision"],
                "mode": "incremental",
                "file_refs": [{"binding_id": binding, "file_id": "3", "size": 4, "sha1": "a" * 40}],
            },
        )
        full_id, incremental_id = full["job_id"], incremental["job_id"]
        assert full_id != incremental_id
        async with asyncio.timeout(10):
            assert await asyncio.gather(*(runtime.run_once(runtime.jobs.clock()) for _ in range(2))) == [True, True]
        assert set(reservations) == {full_id, incremental_id} and len(set(reservations.values())) == 1

        jobs = [await read(f"jobs/{job_id}") for job_id in (full_id, incremental_id)]
        for job in jobs:
            assert job["state"] == "succeeded", job
            assert job["effects"] == {"verified_files": 1, "committed_artifacts": 1, "unknown_operations": 0}
        changed, unchanged = sorted(jobs, key=lambda job: job["result"]["changed"], reverse=True)
        assert (changed["result"]["changed"], unchanged["result"]["changed"]) == (1, 0)
        assert unchanged["postprocess"]["notify"] == []

        (artifact,) = (await read("artifacts"))["items"]
        assert (artifact["profile_id"], artifact["binding_id"], artifact["file_id"], artifact["relative_path"]) == (
            profile["profile_id"],
            binding,
            "3",
            "Film.strm",
        )
        target = output / "Film.strm"
        assert sorted(output.iterdir()) == [target]
        content = target.read_bytes()
        assert staged == [sha256(content).hexdigest()]
        query = parse_qs(urlsplit(content.decode().strip()).query)
        (grant_id,) = query["grant"]
        (token,) = query["token"]
        grants = await runtime.db.fetchall("SELECT artifact_id,grant_id,revoked_at_ms FROM mw_playback_grants")
        assert [tuple(row) for row in grants] == [(artifact["artifact_id"], grant_id, None)]
        await runtime.grants.validate(artifact["artifact_id"], grant_id, token)

        operations = await runtime.db.fetchall("SELECT job_id,operation_key,state FROM mw_operation_receipts WHERE kind='write_strm'")
        assert [tuple(row) for row in operations] == [(changed["job_id"], reservations[changed["job_id"]], "confirmed")]
        events = await runtime.db.fetchall("SELECT event_id,job_id FROM mw_job_events WHERE event_type='strm.changed'")
        (event,) = events
        assert event["job_id"] == changed["job_id"]
        (notice,) = (await read("deliveries"))["items"]
        assert (notice["kind"], notice["job_id"], notice["source_event_id"], notice["state"]) == ("notify", changed["job_id"], event["event_id"], "pending")
        assert await runtime.delivery.run_once(runtime.jobs.clock()) == 1
        assert await runtime.delivery.run_once(runtime.jobs.clock()) == 0
        done = await read(f"deliveries/{notice['event_id']}")
        assert done["state"] == "skipped" and done["channels"] == ["dummy"]


@pytest.mark.asyncio
async def test_manual_full_run_scans_then_resumes_after_reopen(tmp_path):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    output.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()

    @asynccontextmanager
    async def session():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
            yield client, app.state.media_workflows

    async def read_job(client, job_id):
        response = await client.get(f"/api/media/jobs/{job_id}")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    async def submit(client, route, key, body, status):
        response = await client.post("/api/media/" + route, headers={"Idempotency-Key": key}, json=body)
        assert response.status_code == status, response.text
        return response.json()["data"]

    async with session() as (client, runtime):
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "1", "0", "Film.mkv", False, 100, None, None, None))
        profile = await submit(
            client,
            "strm-profiles",
            "profile",
            {"name": "Films", "output_root": str(output), "binding_id": binding, "cloud_root_id": "0", "base_url": "https://media.test"},
            201,
        )
        route = f"strm-profiles/{profile['profile_id']}/runs"
        body = {"expected_revision": profile["revision"], "mode": "full"}
        receipt = await submit(client, route, "run", body, 202)
        assert (await read_job(client, receipt["job_id"]))["kind"] == "library.scan"
        assert await runtime.run_once(runtime.jobs.clock())
        scanned = await read_job(client, receipt["job_id"])
        assert scanned["state"] == "succeeded"
        child = await read_job(client, scanned["result"]["strm_job_id"])
        assert (child["kind"], child["state"], child["parent_job_id"]) == ("strm.generate", "queued", receipt["job_id"])
        assert list(output.iterdir()) == []

    async with session() as (client, runtime):
        assert await submit(client, route, "run", body, 202) == receipt
        assert await runtime.run_once(runtime.jobs.clock())
        generated = await read_job(client, child["job_id"])
        assert generated["state"] == "succeeded"
        assert generated["effects"]["committed_artifacts"] == 1
        assert [target.name for target in output.iterdir()] == ["Film.strm"]
        rows = (await client.get("/api/media/jobs")).json()["data"]["items"]
        assert {row["job_id"] for row in rows} == {receipt["job_id"], child["job_id"]}

        del drive.entries[binding, "1"]
        failed_receipt = await submit(client, route, "incomplete", body, 202)
        drive.pages[binding, "0", None] = MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "test credentials unavailable")
        assert await runtime.run_once(runtime.jobs.clock())
        failed = await read_job(client, failed_receipt["job_id"])
        assert failed["state"] == "failed"
        assert failed["error"]["code"] == "CREDENTIAL_UNAVAILABLE"
        rows = (await client.get("/api/media/jobs")).json()["data"]["items"]
        assert all(row["parent_job_id"] != failed_receipt["job_id"] for row in rows)
        assert [target.name for target in output.iterdir()] == ["Film.strm"]


@pytest.mark.asyncio
async def test_cancelling_scan_before_completion_also_cancels_its_queued_strm_generation(tmp_path, monkeypatch):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    child_submitted = asyncio.Event()
    complete_scan = asyncio.Event()

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "1", "0", "Film.mkv", False, 100, None, None, None))
        response = await client.post(
            "/api/media/strm-profiles",
            headers={"Idempotency-Key": "profile"},
            json={"name": "Films", "output_root": str(tmp_path), "binding_id": binding, "cloud_root_id": "0", "base_url": "https://media.test"},
        )
        assert response.status_code == 201, response.text
        profile = response.json()["data"]
        response = await client.post(
            f"/api/media/strm-profiles/{profile['profile_id']}/runs",
            headers={"Idempotency-Key": "run"},
            json={"expected_revision": profile["revision"], "mode": "full"},
        )
        assert response.status_code == 202, response.text
        parent_id = response.json()["data"]["job_id"]

        follow_scan = runtime.strm_commands.follow_scan

        async def wait_before_finishing_parent(execution, snapshot_id):
            child_id = await follow_scan(execution, snapshot_id)
            child_submitted.set()
            await complete_scan.wait()
            return child_id

        monkeypatch.setattr(runtime.strm_commands, "follow_scan", wait_before_finishing_parent)
        worker = asyncio.create_task(runtime.run_once(runtime.jobs.clock()))
        try:
            await asyncio.wait_for(child_submitted.wait(), 5)
            running = await runtime.jobs.get(parent_id)
            assert running["state"] == "running"
            cancelled = await client.post(
                f"/api/media/jobs/{parent_id}/cancel",
                headers={"Idempotency-Key": "stop"},
                json={"expected_revision": running["revision"]},
            )
            assert cancelled.status_code == 202, cancelled.text
            assert cancelled.json()["data"]["state"] == "cancel_requested"
            page = await runtime.jobs.list(kind="strm.generate")
            (child,) = page["items"]
            assert child["parent_job_id"] == parent_id
            assert child["state"] == "cancelled"
        finally:
            complete_scan.set()
            await worker
        assert not list(tmp_path.glob("*.strm"))


@pytest.mark.asyncio
async def test_profile_points_to_the_latest_run_then_its_generation_job(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "1", "0", "Film.mkv", False, 100, None, None, None))
        response = await client.post(
            "/api/media/strm-profiles",
            headers={"Idempotency-Key": "profile"},
            json={"name": "Films", "output_root": str(tmp_path), "binding_id": binding, "cloud_root_id": "0", "base_url": "https://media.test"},
        )
        assert response.status_code == 201, response.text
        profile = response.json()["data"]
        route = f"/api/media/strm-profiles/{profile['profile_id']}"
        now = runtime.jobs.clock()
        runtime.jobs.clock = lambda: now

        async def submit(key):
            reply = await client.post(
                route + "/runs",
                headers={"Idempotency-Key": key},
                json={"expected_revision": profile["revision"], "mode": "full"},
            )
            assert reply.status_code == 202, reply.text
            return reply.json()["data"]["job_id"]

        first = await submit("first")
        now += 100
        latest = await submit("latest")
        latest_started = (await runtime.jobs.get(latest))["created_at"]
        now += 100
        assert await runtime.run_once(now)
        assert (await runtime.jobs.get(first))["result"].get("strm_job_id")
        visible = (await client.get(route)).json()["data"]
        assert (visible["last_job_id"], visible["last_run_at"], visible["last_outcome"]) == (latest, latest_started, "queued")

        assert await runtime.run_once(now)
        generated = (await runtime.jobs.get(latest))["result"]["strm_job_id"]
        visible = (await client.get(route)).json()["data"]
        assert (visible["last_job_id"], visible["last_run_at"], visible["last_outcome"]) == (generated, latest_started, "queued")
