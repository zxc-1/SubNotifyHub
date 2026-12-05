import pytest

from domain.media_workflows.models import CloudEntry, CommandContext
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.secrets import SecretsStore
from tests.media_workflows_fake_drive import FakeDrive


@pytest.mark.asyncio
async def test_workbench_freezes_only_selected_opaque_leaves_and_hides_passcode(tmp_path):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.library.share_analysis import ShareWorkbench
    from services.media_workflows.library.share_receive import ShareReceiveJobs
    from services.media_workflows.library.staging import StagingService
    from services.media_workflows.stores.receipts import ReceiptStore

    class Source:
        async def page(self, credential, parent_id, cursor):
            assert credential["receive_code"] == "safe-fake-password"
            if parent_id == "0":
                return (
                    [{"id": "11", "name": "First", "is_dir": True, "size": None}, {"id": "12", "name": "Second", "is_dir": True, "size": None}],
                    None,
                    True,
                )
            return ([{"id": "101" if parent_id == "11" else "102", "name": "Film.mkv", "is_dir": False, "size": 20}], None, True)

    class Drive(FakeDrive):
        def __init__(self):
            super().__init__()
            self.received = []

        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.received.append(source_file_id)
            self.add(CloudEntry(binding_id, "900", parent_id, "Film.mkv", False, 20, None, None, None))

    drive = Drive()
    path = tmp_path / "workbench.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    try:
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('binding','pan115','p','env','verified',0)"
        )
        requests, jobs, plans, secrets = IdempotencyStore(db, vault), JobStore(db), PlanStore(db), SecretsStore(db, vault)
        workbench = ShareWorkbench(Source(), plans, secrets, jobs, requests)
        receipts = ReceiptStore(db, jobs)
        transfer = ShareReceiveJobs(workbench, drive, jobs, receipts, StagingService(drive, jobs, receipts))
        dispatcher = PlanDispatcher(plans, share_receive=transfer.execute_plan, share_receive_control=transfer.reconcile_plan)
        plan_commands = PlanCommands(plans, jobs, requests, dispatcher)
        registry = JobRegistry()
        registry.register("share.analyze", workbench.handle)
        registry.register("plan.build", workbench.build_receive_plan)
        registry.register("plan.execute", dispatcher.execute, control=dispatcher.control)
        runner = JobRunner(jobs, registry, worker_id="test", lease_ms=5000, heartbeat_ms=100)
        context = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
        _, accepted = await workbench.create(
            context, "analyze", {"provider": "pan115", "url": "https://115.com/s/share123", "password": "safe-fake-password", "mode": "raw"}
        )
        assert await runner.run_once()
        analysis_id = accepted["job_id"]
        snapshot = await workbench.get(analysis_id)
        assert snapshot["complete"]
        selected_root = next(item for item in snapshot["directories"] if item["relative_path"] == "First")
        _, branch = await workbench.create(
            context,
            "analyze-first",
            {
                "provider": "pan115",
                "url": "https://115.com/s/share123",
                "password": "safe-fake-password",
                "mode": "raw",
                "root_entry_key": selected_root["entry_key"],
            },
        )
        assert await runner.run_once()
        only = await workbench.files(branch["job_id"])
        assert [item["relative_path"] for item in only["items"]] == ["Film.mkv"]
        page = await workbench.files(analysis_id, limit=1)
        selected = page["items"][0]
        assert selected["relative_path"] == "First/Film.mkv"
        assert selected["entry_key"] != "101" and "id" not in selected
        assert (await workbench.files(analysis_id, cursor=page["next_cursor"]))["items"][0]["relative_path"] == "Second/Film.mkv"
        row = await db.fetchone("SELECT input_json,result_json FROM mw_jobs WHERE job_id=?", (analysis_id,))
        assert all("safe-fake-password" not in value and "https://" not in value for value in row)
        _, preview = await workbench.request_receive(
            context,
            "receive",
            analysis_id,
            {
                "expected_revision": (await workbench.get(analysis_id))["revision"],
                "selection": {"entry_keys": [selected["entry_key"]]},
                "binding_id": "binding",
                "target_root_id": "0",
            },
        )
        assert await runner.run_once()
        plan_id = (await jobs.get(preview["job_id"]))["result"]["plan_id"]
        actions = (await plans.actions(plan_id))["items"]
        assert [action["after"]["relative_path"] for action in actions if action["kind"] == "receive"] == ["First/Film.mkv"]
        assert drive.calls == []
        plan = await plans.get(plan_id)
        _, confirmed = await plan_commands.execute(context, "confirm", plan_id, expected_revision=1, digest=plan["digest"])
        assert await runner.run_once()
        result = await jobs.get(confirmed["job_id"])
        assert result["state"] == "succeeded", result
        assert drive.received == ["101"]
        target = await drive.stat("binding", "900")
        assert (await drive.stat("binding", target.parent_id)).name == "First"
        assert (await plans.get(plan_id))["state"] == "complete"
    finally:
        await db.close()


def test_share_workbench_openapi_publishes_read_and_receive_routes():
    from fastapi import FastAPI

    from admin.routes_media_share_analyses import router

    app = FastAPI()
    app.include_router(router)
    paths = app.openapi()["paths"]
    assert "post" in paths["/api/media/share-analyses"]
    assert "get" in paths["/api/media/share-analyses/{analysis_id}/files"]
    assert "post" in paths["/api/media/share-analyses/{analysis_id}/receive-plans"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("errno", "message", "state", "code"),
    [
        (4100010, "分享已取消", "failed", "SHARE_SOURCE_EXPIRED"),
        (1234567, "访问码不正确", "failed", "SHARE_ACCESS_REJECTED"),
        (1234567, "没有权限读取分享", "failed", "SHARE_ACCESS_REQUIRED"),
        (1234567, "暂时不可用", "waiting_retry", "SHARE_SOURCE_UNAVAILABLE"),
        (1234567, "未识别的响应", "failed", "SHARE_SOURCE_UNAVAILABLE"),
    ],
)
async def test_workbench_records_provider_snapshot_rejections(media_client, monkeypatch, errno, message, state, code):
    import httpx

    from integrations.share115.share115_client import Share115Client

    requests = []

    def snapshot(request):
        requests.append((request.method, request.url.path))
        return httpx.Response(200, json={"state": False, "errno": errno, "error": message, "trace": "private-provider-diagnostic"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(snapshot)) as provider:

        async def get_client(self):
            return provider

        monkeypatch.setattr(Share115Client, "_get_client", get_client)
        response = await media_client.post(
            "/api/media/share-analyses",
            headers={"Idempotency-Key": "read-share"},
            json={"url": "https://115.com/s/sample", "password": "private-code", "mode": "raw"},
        )
        assert response.status_code == 202
        job_id = response.json()["data"]["job_id"]
        assert await media_client.runtime.run_once(media_client.runtime.jobs.clock())
    result = await media_client.get(f"/api/media/jobs/{job_id}")
    job = result.json()["data"]
    assert (job["state"], job["error"]["code"]) == (state, code)
    assert requests == [("GET", "/share/snap")]
    assert "private-code" not in result.text and "private-provider-diagnostic" not in result.text
    assert (await media_client.runtime.db.fetchone("SELECT COUNT(*) FROM mw_operation_receipts"))[0] == 0


@pytest.mark.asyncio
async def test_mixed_share_keeps_only_selected_owned_file_for_mounted_playback(tmp_path, monkeypatch):
    import httpx

    from crawler import public_host_guard
    from domain.media_workflows.models import PlaybackTarget
    from integrations.media_workflows.playback_http import PlaybackHttp
    from integrations.share115.share115_client import Share115Client
    from tests.media_workflows_support import build_test_app

    picked_name = "Wayfarer.2025.mkv"
    content = b"wayfarer"
    digest = "a" * 40
    manifest = {
        0: [
            {"cid": "11", "pid": "0", "n": "Wayfarer", "fc": 0, "s": len(content)},
            {"cid": "12", "n": "Harbor", "is_dir": 1},
            {"cid": "13", "n": "Night Watch", "is_dir": 1},
            {"fid": "104", "n": "untitled.bin", "s": 999},
        ],
        11: [{"fid": "101", "cid": "11", "fc": 1, "n": picked_name, "s": len(content), "sha": digest}],
        12: [{"fid": "102", "n": "Harbor.2024.mkv", "s": 7}],
        13: [{"fid": "103", "n": "Night.Watch.S01E02.mkv", "s": 9}],
    }

    async def snap(self, *, share_code, receive_code, cid, offset, limit):
        assert (share_code, receive_code, offset) == ("mixed", "fixture", 0)
        return {"state": True, "data": {"count": len(manifest[cid]), "list": manifest[cid]}}

    class Drive(FakeDrive):
        def __init__(self):
            super().__init__()
            self.receives = []

        async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
            self.receives.append(source_file_id)
            assert source_file_id == "101"
            self.add(CloudEntry(binding_id, "900", parent_id, picked_name, False, len(content), digest, "owned-pickcode", None))

    drive = Drive()
    db_path = tmp_path / "share-runtime.db"
    output = tmp_path / "emby"
    output.mkdir()
    await apply_migrations(db_path)
    MediaSecretVault.initialize(db_path)
    monkeypatch.setattr(Share115Client, "snap", snap)

    async def resolve_host(host, port):
        assert host == "files.115.com"
        return ["8.8.8.8"]

    def upstream(request):
        assert request.url.path == "/owned/900"
        return httpx.Response(200, headers={"Content-Type": "video/mp4", "Content-Length": str(len(content))}, stream=httpx.ByteStream(content))

    monkeypatch.setattr(public_host_guard, "resolve_host", resolve_host)
    app = build_test_app(db_path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client,
        httpx.AsyncClient(transport=public_host_guard.PublicHostTransport(httpx.MockTransport(upstream))) as fake_upstream,
    ):
        runtime = app.state.media_workflows
        await runtime.playback.http.close()
        runtime.playback.http = PlaybackHttp(client=fake_upstream)

        async def get(route):
            response = await client.get(f"/api/media{route}")
            assert response.status_code == 200, response.text
            return response.json()["data"]

        async def post(route, key, payload):
            response = await client.post(f"/api/media{route}", headers={"Idempotency-Key": key}, json=payload)
            assert response.is_success, response.text
            return response.json()["data"]

        async def finish(receipt):
            assert await runtime.run_once(runtime.jobs.clock())
            job = await get(f"/jobs/{receipt['job_id']}")
            assert job["state"] == "succeeded", job
            return job["result"]

        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        drive.add(CloudEntry(binding, "50", "0", "Received", True, 0, None, None, None))
        accepted = await post("/share-analyses", "mixed", {"url": "https://115.com/s/mixed", "password": "fixture", "mode": "raw"})
        analysis = (await finish(accepted))["analysis_id"]
        view = await get(f"/share-analyses/{analysis}")
        listing = await get(f"/share-analyses/{analysis}/files")
        assert view["complete"] and view["summary"]["files"] == 4
        assert {row["name"] for row in listing["items"]} == {picked_name, "Harbor.2024.mkv", "Night.Watch.S01E02.mkv", "untitled.bin"}
        preview = await finish(
            await post(
                f"/share-analyses/{analysis}/receive-plans",
                "select-wayfarer",
                {
                    "expected_revision": view["revision"],
                    "selection": {"group_keys": ["Wayfarer"]},
                    "binding_id": binding,
                    "target_root_id": "50",
                },
            )
        )
        plan_id = preview["plan_id"]
        plan = await get(f"/plans/{plan_id}")
        actions = await get(f"/plans/{plan_id}/actions")
        assert [item["after"]["relative_path"] for item in actions["items"]] == [f"Wayfarer/{picked_name}"]
        assert drive.receives == []
        confirmation = {"expected_revision": plan["revision"], "digest": plan["digest"]}
        receipt = await post(f"/plans/{plan_id}/execute", "receive-once", confirmation)
        delivery = await finish(receipt)
        assert await post(f"/plans/{plan_id}/execute", "receive-once", confirmation) == receipt
        assert drive.receives == ["101"]
        (target,) = delivery["targets"]
        assert (await get("/jobs/" + receipt["job_id"]))["effects"] == {"verified_files": 1, "committed_artifacts": 0, "unknown_operations": 0}
        assert (target["binding_id"], target["file_id"], target["size"], target["sha1"]) == (binding, "900", len(content), digest)
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_subscriptions"))[0] == 0
        drive.playback[binding, "900"] = PlaybackTarget("https://files.115.com/owned/900", {"User-Agent": "BoundFixture"}, None, False, True)

        profile = await post(
            "/strm-profiles",
            "owned-profile",
            {
                "name": "Received",
                "binding_id": binding,
                "cloud_root_id": "50",
                "output_root": str(output),
                "base_url": "https://media.test",
            },
        )
        result = await finish(
            await post(
                f"/strm-profiles/{profile['profile_id']}/runs",
                "verified-incremental",
                {
                    "expected_revision": profile["revision"],
                    "mode": "incremental",
                    "file_refs": [{"binding_id": binding, "file_id": target["file_id"], "size": target["size"], "sha1": target["sha1"]}],
                },
            )
        )
        assert result["committed_artifacts"] == 1
        (artifact,) = (await get("/artifacts"))["items"]
        assert artifact["file_id"] == "900"
        links = list(output.rglob("*.strm"))
        assert [path.relative_to(output).as_posix() for path in links] == ["Wayfarer/Wayfarer.2025.strm"]
        response = await client.get(links[0].read_text().strip(), headers={"User-Agent": "Fixture"})
        assert (response.status_code, response.content) == (200, content)
        assert [call[:3] for call in drive.calls if call[0] == "playback"] == [("playback", binding, "900")]
