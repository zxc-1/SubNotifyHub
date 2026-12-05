from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from tests.integration.netdisk_rapid_powerlist_fake_support import (
    CONTENT,
    NATIVE_RUNTIME_CASES,
    TARGET_CID,
    NativeHTTPFakeServer,
    NativePan115SDKBoundary,
    synthetic_credentials,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def external_boundaries(monkeypatch):
    import socket

    import p115oss.api

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda host, port=None, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]
    )
    monkeypatch.setattr(
        p115oss.api,
        "upload_token",
        lambda **kwargs: {"StatusCode": 200, "AccessKeyId": "synthetic", "AccessKeySecret": "synthetic", "SecurityToken": "synthetic"},
    )


@asynccontextmanager
async def native_app(tmp_path, monkeypatch, server, sdk, *, openlist_url="", store=None):
    def build_sdk(cookie):
        assert cookie == "UID=synthetic"
        return sdk

    monkeypatch.setattr("services.netdisk_rapid.runtime_factory._build_pan115_sdk_client", build_sdk)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: {"username": "synthetic-admin"}
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE="UID=synthetic",
        OPENLIST_BASE_URL=openlist_url,
        OPENLIST_TOKEN="synthetic-unused",
        NETDISK_RAPID_SPOOL_MIN_FREE_BYTES=0,
    )
    app.state.settings = settings
    async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as source_http:
        runtime = await NetdiskRapidRuntimeFactory(
            settings=settings, store=store or AsyncInMemoryNetdiskRapidStore(), http_client=source_http, spool_root=tmp_path / "spool"
        ).startup(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://admin.test") as admin:
            try:
                yield admin, runtime
            finally:
                await runtime.shutdown()


async def configure_and_list(admin, case):
    configured = await admin.put(f"/api/netdisk-rapid/sources/{case.provider}", json={"values": synthetic_credentials(case.provider)})
    assert configured.status_code == 200, configured.text
    listing = await admin.post("/api/netdisk-rapid/shares/list", json={"raw_url": case.url})
    assert listing.status_code == 200, listing.text
    assert listing.json()["data"].get("entries"), listing.text
    return listing.json()["data"]


async def submit_file(admin, case):
    response = await admin.post(
        "/api/netdisk-rapid/shares/selection", json={"raw_url": case.url, "refs": [case.source_ref], "target_type": "115_normal", "target_cid": TARGET_CID}
    )
    assert response.status_code == 202, response.text
    return response.json()["data"]


async def finish(admin, runtime, receipt):
    await asyncio.wait_for(runtime.worker.join(), timeout=10)
    page = await admin.get("/api/netdisk-rapid/tasks")
    assert page.status_code == 200, page.text
    assert not runtime.worker.last_errors, runtime.worker.last_errors
    tasks, _ = await runtime.store.list_tasks(limit=100, cursor=None, status=None)
    assert tasks, receipt
    for task in tasks:
        detail = await admin.get(f"/api/netdisk-rapid/tasks/{task.task_id}")
        assert detail.status_code == 200
    return tasks


async def test_aliyun_folder_dispatch_preserves_scope_for_pagination_selection_and_reopen(tmp_path, monkeypatch):
    from services.netdisk_connections.task_secrets import TaskSecretService
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.native.models import SourceLocator

    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "aliyun")
    upstream = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=True)
    lists = []

    def item(ref, parent, *, folder=False):
        return {"file_id": ref, "parent_file_id": parent, "name": ref if folder else f"{ref}.mkv", "type": "folder" if folder else "file", "size": 100}

    async def source_http(request):
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/v2/share_link/get_share_token":
            assert body["share_id"] == "fixture-share"
        if path == "/v2/file/get":
            assert body == {"share_id": "fixture-share", "file_id": "alpha"}
            return httpx.Response(200, json=item("alpha", "root", folder=True))
        if path == "/adrive/v3/file/list":
            assert body["share_id"] == "fixture-share"
            parent, cursor = body["parent_file_id"], body["marker"]
            lists.append((parent, cursor))
            rows, next_marker = {
                ("root", ""): ([item("alpha", "root", folder=True), item("beta", "root", folder=True)], ""),
                ("alpha", ""): ([item("nested", "alpha", folder=True)], "alpha-page-2"),
                ("alpha", "alpha-page-2"): ([item("alpha-video", "alpha")], ""),
                ("nested", ""): ([item("nested-video", "nested")], ""),
                ("beta", ""): ([item("other-video", "beta")], ""),
            }[parent, cursor]
            return httpx.Response(200, json={"items": rows, "next_marker": next_marker})
        assert path not in {"/adrive/v4/batch", "/adrive/v2/file/createWithFolders", "/v2/file/get_download_url"}, path
        return await upstream(request)

    async def keep_local(_id):
        return None

    prefix = "/api/netdisk-rapid/"
    alpha = "https://www.alipan.com/s/fixture-share/folder/alpha"
    beta = "https://www.aliyundrive.com/s/fixture-share/folder/beta"
    whole = "https://www.aliyundrive.com/s/fixture-share"
    database = tmp_path / "rapid.db"
    async with native_app(tmp_path, monkeypatch, source_http, sdk, store=PersistentNetdiskRapidStore(database)) as (admin, runtime):
        configured = await admin.put(prefix + "sources/aliyun", json={"values": synthetic_credentials(case.provider)})
        assert configured.status_code == 200, configured.text
        service = runtime.facade.task_service
        monkeypatch.setattr(service, "_enqueue", keep_local)
        monkeypatch.setattr(service.batch_worker, "enqueue_batch", keep_local)

        async def list_refs(url, cid="0"):
            response = await admin.post(prefix + "shares/list", json={"raw_url": url, "cid": cid})
            assert response.status_code == 200, response.text
            return {entry["ref"] for entry in response.json()["data"]["entries"]}

        assert await list_refs(whole) == {"alpha", "beta"}
        lists.clear()
        assert await list_refs(alpha) == {"nested", "alpha-video"}
        assert lists == [("alpha", ""), ("alpha", "alpha-page-2")]
        assert await list_refs(beta) == {"other-video"}
        assert await list_refs(alpha, "nested") == {"nested-video"}

        lists.clear()
        preview = await runtime.facade.preview_selection(raw_url=alpha, password=None, refs=["alpha"])
        assert (preview.file_count, preview.total_bytes) == (2, 200)
        assert lists == [("alpha", ""), ("alpha", "alpha-page-2"), ("nested", "")]

        selection = {"raw_url": alpha, "refs": ["other-video"], "target_type": "115_normal", "target_cid": TARGET_CID}
        rejected = await admin.post(prefix + "shares/selection", json=selection)
        assert rejected.status_code == 400 and rejected.json()["error"]["code"] == "NATIVE_SELECTION_LOCATOR_NOT_FOUND"
        foreign = await admin.post(prefix + "shares/list", json={"raw_url": alpha, "cid": "beta"})
        assert foreign.status_code == 400 and foreign.json()["error"]["code"] == "NATIVE_SELECTION_LOCATOR_NOT_FOUND"

        receipt = await admin.post(prefix + "shares/selection", json={**selection, "refs": ["alpha-video"]})
        assert receipt.status_code == 202, receipt.text
        task = await runtime.store.get_task(receipt.json()["data"][0]["task_id"])
        assert (task.source_share_id, task.source_entry_ref, task.source_entry_path) == ("fixture-share", "alpha-video", "/alpha-video.mkv")
        batch = await admin.post(prefix + "tasks", json={"source_type": "share_url", "raw_url": alpha, "target_type": "115_normal", "target_cid": TARGET_CID})
        assert batch.status_code == 202, batch.text
        reopened = PersistentNetdiskRapidStore(database)
        secrets = TaskSecretService(store=RapidCredentialStore(reopened))
        record = await reopened.get_batch(batch.json()["data"]["batch_id"])
        task = await reopened.get_task(task.task_id)
        assert (record.source_share_id, record.source_entry_ref, record.source_entry_path) == ("fixture-share", "alpha", "/")

        provider = runtime.source_registry.get("aliyun")
        wire = await provider._client()
        async with secrets.lease(secret_ref=record.source_secret_ref, owner_type="batch", owner_id=record.batch_id, provider_id="aliyun") as secret:
            assert secret.scope_root_ref == "alpha" and secret.password is None
            lists.clear()
            page = await provider.expand_selection(SourceLocator("aliyun", "fixture-share", "alpha", "/"), cursor=None, page_size=50, access_secret=secret)
            assert {entry.entry_ref for entry in page.entries} == {"alpha-video", "nested-video"}
            assert lists == [("alpha", ""), ("alpha", "alpha-page-2"), ("nested", "")]
        async with secrets.lease(secret_ref=task.source_secret_ref, owner_type="task", owner_id=task.task_id, provider_id="aliyun") as secret:
            assert secret.scope_root_ref == "alpha"
            async with provider._credential_lease("share_read", None) as active:
                lists.clear()
                with pytest.raises(NetdiskRapidError) as missing:
                    await wire.resolve(
                        task=task, share_id="fixture-share", entry_ref="other-video", password=None, credential=active, scope_root_ref=secret.scope_root_ref
                    )
                assert missing.value.code == "NATIVE_SELECTION_LOCATOR_NOT_FOUND"
                assert lists == [("alpha", ""), ("alpha", "alpha-page-2"), ("nested", "")]
        assert upstream.copies == upstream.mkdir_calls == sdk.upload_calls == 0


@pytest.mark.parametrize("case", NATIVE_RUNTIME_CASES, ids=lambda case: case.provider)
@pytest.mark.parametrize("openlist_url", ["", "https://openlist.unreachable"])
async def test_native_nine_sources_use_management_entry_and_115_cookie_once(tmp_path, monkeypatch, case, openlist_url):
    server = NativeHTTPFakeServer(case, include_hash=True)
    sdk = NativePan115SDKBoundary(rapid_hit=case.has_sha1)
    async with native_app(tmp_path, monkeypatch, server, sdk, openlist_url=openlist_url) as (admin, runtime):
        capabilities = await admin.get("/api/netdisk-rapid/capabilities")
        assert capabilities.json()["data"]["mode"] == "native"
        assert len(capabilities.json()["data"]["providers"]) == 9
        assert set(runtime.source_registry.provider_ids()) == {case.provider for case in NATIVE_RUNTIME_CASES}
        listing = await configure_and_list(admin, case)
        assert listing["entries"][0]["ref"] == case.source_ref
        receipt = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipt)
        assert len(tasks) == 1
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert json.loads(tasks[0].upload_checkpoint_json)["target_file_id"] == "115-file"
        assert len(sdk.rapid_calls) == 1
        assert sdk.metadata_calls == ["115-file"]
        if case.has_sha1:
            assert sdk.upload_calls == 0
            assert server.body_ranges == [(0, 128 * 1024 - 1)]
            assert not list((tmp_path / "spool").rglob("*.ready"))
        else:
            assert sdk.upload_calls == 1
            assert server.body_ranges == [(0, len(CONTENT) - 1)]
        assert not any("openlist" in str(request.url) for request in server.requests)
        assert tasks[0].spool_path is None
        if case.provider in {"quark", "uc"}:
            assert server.copies == server.mkdir_calls == 0
            assert await runtime.store.list_temp_resources(provider=case.provider) == ()
        assert all(
            type(runtime.source_registry.get(provider)).__module__.startswith("services.netdisk_rapid.native.providers")
            for provider in runtime.source_registry.provider_ids()
        )


async def test_aliyun_rejected_refresh_remains_actionable_after_restart_and_reauthorization(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "aliyun")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=True)
    refresh_requests = []

    async def source_http(request):
        if request.url.host == "auth.alipan.com" and request.url.path == "/v2/account/token":
            body = json.loads(request.content)
            refresh_requests.append(body["refresh_token"])
            if body["refresh_token"] == "synthetic-expired-refresh":
                return httpx.Response(400, json={"code": "InvalidParameter.RefreshToken", "message": "private-response-detail"})
            assert body["refresh_token"] == "synthetic-new-refresh"
            return httpx.Response(200, json={"access_token": "synthetic-new-access", "refresh_token": "synthetic-rotated-refresh", "expires_in": 3600})
        return await server(request)

    db_path = tmp_path / "runtime.db"
    for attempt in range(2):
        async with native_app(tmp_path, monkeypatch, source_http, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
            if attempt == 0:
                configured = await admin.put(
                    "/api/netdisk-rapid/sources/aliyun",
                    json={"values": {"refresh_token": "synthetic-expired-refresh", "access_token": "synthetic-old-access"}},
                )
                assert configured.status_code == 200
            revision = (await runtime.credentials.get_account("aliyun")).credential_revision
            rejected = await admin.post("/api/netdisk-rapid/shares/list", json={"raw_url": case.url})
            assert rejected.status_code == 400
            assert rejected.json()["error"]["code"] == "NATIVE_AUTH_REQUIRED"
            assert "Reconnect the source account" in rejected.json()["error"]["message"]
            assert all(secret not in rejected.text for secret in ("private-response-detail", "synthetic-expired-refresh", "synthetic-old-access"))
            assert (await runtime.credentials.get_account("aliyun")).credential_revision == revision == 1
            assert server.requests == []
            assert await runtime.store.list_temp_resources(provider="aliyun") == ()
            tasks, _ = await runtime.store.list_tasks(limit=100, cursor=None, status=None)
            assert tasks == ()
    assert refresh_requests == ["synthetic-expired-refresh"] * 2

    async with native_app(tmp_path, monkeypatch, source_http, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        configured = await admin.put(
            "/api/netdisk-rapid/sources/aliyun", json={"values": {"refresh_token": "synthetic-new-refresh", "access_token": "synthetic-new-access"}}
        )
        assert configured.status_code == 200
        listing = await admin.post("/api/netdisk-rapid/shares/list", json={"raw_url": case.url})
        assert listing.status_code == 200, listing.text
        assert listing.json()["data"]["entries"][0]["ref"] == case.source_ref
        assert (await runtime.credentials.get_account("aliyun")).credential_revision == 3
        tasks, _ = await runtime.store.list_tasks(limit=100, cursor=None, status=None)
        assert tasks == ()
        assert await runtime.store.list_temp_resources(provider="aliyun") == ()
    assert refresh_requests == ["synthetic-expired-refresh", "synthetic-expired-refresh", "synthetic-new-refresh"]
    assert server.copies == server.mkdir_calls == 0
    assert server.body_ranges == []
    assert sdk.rapid_calls == [] and sdk.upload_calls == 0


@pytest.mark.parametrize("provider_id", ["uc", "pikpak"])
async def test_anonymous_sources_submit_through_management_without_account_token(tmp_path, monkeypatch, provider_id):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == provider_id)
    server = NativeHTTPFakeServer(case, include_hash=False)
    sdk = NativePan115SDKBoundary(rapid_hit=True)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        if provider_id == "pikpak":
            configured = await admin.put(
                "/api/netdisk-rapid/sources/pikpak", json={"values": {"device_id": "anonymous-device", "captcha_token": "anonymous-captcha"}}
            )
            assert configured.status_code == 200
        listing = await admin.post("/api/netdisk-rapid/shares/list", json={"raw_url": case.url})
        assert listing.status_code == 200, listing.text
        assert listing.json()["data"]["entries"][0]["ref"] == case.source_ref
        tasks = await finish(admin, runtime, await submit_file(admin, case))
        assert tasks[0].status.value == "success"
        assert tasks[0].transfer_mode.value == "target_hash_rapid"
        assert sdk.upload_calls == 0
        assert server.body_ranges == [(0, len(CONTENT) - 1)]
        assert server.copies == server.mkdir_calls == 0
        assert await runtime.store.list_temp_resources(provider=provider_id) == ()
        assert all(not request.headers.get("Authorization") and not request.headers.get("Cookie") for request in server.requests)


@pytest.mark.parametrize("case", NATIVE_RUNTIME_CASES, ids=lambda case: case.provider)
async def test_native_nine_sources_hash_miss_spools_once_and_uploads_original(tmp_path, monkeypatch, case):
    server = NativeHTTPFakeServer(case, include_hash=True)
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        tasks = await finish(admin, runtime, await submit_file(admin, case))
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert tasks[0].transfer_mode.value == "target_native_upload"
        assert len(sdk.rapid_calls) == 1
        assert len(sdk.upload_init_calls) == 1
        assert sdk.upload_calls == 1
        assert sdk.metadata_calls == ["115-file"]
        assert server.body_ranges.count((0, len(CONTENT) - 1)) == 1
        assert len(server.body_ranges) == (2 if case.has_sha1 else 1)
        if case.provider in {"quark", "uc"}:
            assert server.copies == server.mkdir_calls == 0
        assert not list((tmp_path / "spool").rglob("*.ready"))


@pytest.mark.parametrize("invalid_receipt,wrong_parent", [(True, False), (False, True)])
async def test_native_target_receipt_or_parent_failure_never_becomes_success(tmp_path, monkeypatch, invalid_receipt, wrong_parent):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=False, invalid_receipt=invalid_receipt, wrong_parent=wrong_parent)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        tasks = await finish(admin, runtime, await submit_file(admin, case))
        assert tasks[0].status.value == "failed"
        assert tasks[0].error_code == ("TARGET_UPLOAD_RESPONSE_INVALID" if invalid_receipt else "TARGET_UPLOAD_VERIFY_FAILED")
        assert sdk.upload_calls == 1
        assert sdk.metadata_calls == ([] if invalid_receipt else ["115-file"])


async def test_native_directory_selection_expands_and_delivers_one_child(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case, directory=True)
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        listing = await configure_and_list(admin, case)
        assert listing["entries"][0]["is_dir"] is True
        submitted = await admin.post(
            "/api/netdisk-rapid/shares/selection", json={"raw_url": case.url, "refs": ["directory"], "directory": True, "target_cid": TARGET_CID}
        )
        assert submitted.status_code == 202, submitted.text
        batch_id = submitted.json()["data"]["batch_id"]
        await asyncio.wait_for(runtime.batch_worker.join(), timeout=10)
        tasks = await finish(admin, runtime, submitted.json()["data"])
        assert len(tasks) == 1
        assert tasks[0].batch_id == batch_id
        assert tasks[0].status.value == "success"
        batch = await runtime.store.get_batch(batch_id)
        assert batch.success_count == 1 and batch.failed_count == 0
        assert sdk.upload_calls == 1


async def test_native_duplicate_selected_ref_creates_and_uploads_once(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        response = await admin.post(
            "/api/netdisk-rapid/shares/selection", json={"raw_url": case.url, "refs": [case.source_ref, case.source_ref], "target_cid": TARGET_CID}
        )
        assert response.status_code == 202, response.text
        assert len(response.json()["data"]) == 1
        tasks = await finish(admin, runtime, response.json()["data"])
        assert len(tasks) == 1 and tasks[0].status.value == "success"
        assert sdk.upload_calls == 1


async def test_native_cancel_during_source_read_prevents_target_upload(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    server.block_body = True
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        await asyncio.wait_for(server.body_started.wait(), timeout=10)
        task_id = receipts[0]["task_id"]
        cancelled = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        server.body_release.set()
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "cancelled", (tasks[0].error_code, tasks[0].error_message)
        assert sdk.upload_calls == 0
        assert not sdk.rapid_calls
        assert tasks[0].spool_path is None
        assert not list((tmp_path / "spool").rglob("*.ready"))


@pytest.mark.parametrize("provider", ["cloud189", "aliyun"])
async def test_native_shutdown_during_hashing_keeps_saved_copy_for_restart(tmp_path, monkeypatch, provider):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == provider)
    server = NativeHTTPFakeServer(case, include_hash=False, deny_direct=True)
    server.block_body = True
    sdk = NativePan115SDKBoundary(rapid_hit=True)
    db_path = tmp_path / "runtime.db"
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        await asyncio.wait_for(server.body_started.wait(), timeout=10)
        task_id = receipts[0]["task_id"]
        task = await runtime.store.get_task(task_id)
        assert task.status.value == "hashing"
        assert task.source_temp_resource_id
        await runtime.worker.stop_accepting()
        await runtime.worker.drain_or_cancel(timeout=0.02)
        resource = await runtime.store.get_temp_resource(task.source_temp_resource_id)
        assert resource.cleanup_status == "pending"
        assert task.spool_path is None
        assert server.copies == 1
    server.block_body = False
    server.body_release.set()
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert server.copies == 1
        assert server.mkdir_calls == 1
        assert sdk.upload_calls == 0
        resource = await runtime.store.get_temp_resource(tasks[0].source_temp_resource_id)
        assert resource.cleanup_status == "done"


@pytest.mark.parametrize("provider", ["pan123", "aliyun", "quark", "baidu", "cloud189", "thunder"])
async def test_native_restart_resumes_spool_checkpoint_without_downloading_again(tmp_path, monkeypatch, provider):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == provider)
    server = NativeHTTPFakeServer(case, deny_direct=True)
    sdk = NativePan115SDKBoundary(rapid_hit=False, interrupt_once=True)
    db_path = tmp_path / "runtime.db"
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "failed"
        assert tasks[0].error_code == "TARGET_UPLOAD_INTERRUPTED"
        assert tasks[0].upload_checkpoint_json is not None
        assert tasks[0].spool_path is not None
        task_id = tasks[0].task_id
        assert server.body_ranges.count((0, len(CONTENT) - 1)) == 1
        assert server.copies == (0 if provider == "pan123" else 1)
        assert server.mkdir_calls == (0 if provider == "pan123" else 1)
    source_calls = len(server.requests)
    server.revoked = True
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        retry = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/retry")
        assert retry.status_code == 202, retry.text
        tasks = await finish(admin, runtime, retry.json()["data"])
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert sdk.upload_calls == 2
        assert len(sdk.upload_init_calls) == 1
        assert len(sdk.rapid_calls) == 1
        assert sdk.metadata_calls == ["115-file"]
        assert server.body_ranges.count((0, len(CONTENT) - 1)) == 1
        assert len(server.requests) == source_calls
        assert server.copies == (0 if provider == "pan123" else 1)
        assert server.mkdir_calls == (0 if provider == "pan123" else 1)
        assert tasks[0].spool_path is None


async def test_native_no_hash_hit_downloads_once_and_never_ordinary_uploads(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=True)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        tasks = await finish(admin, runtime, await submit_file(admin, case))
        assert tasks[0].status.value == "success"
        assert tasks[0].transfer_mode.value == "target_hash_rapid"
        assert sdk.upload_calls == 0 and len(sdk.rapid_calls) == 1
        assert server.body_ranges == [(0, len(CONTENT) - 1)]


async def test_native_worker_duplicate_delivery_is_idempotent(tmp_path, monkeypatch):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipts)
        await runtime.worker.enqueue_task(tasks[0].task_id)
        repeated = await finish(admin, runtime, receipts)
        assert repeated[0].status.value == "success"
        assert sdk.upload_calls == 1 and len(sdk.rapid_calls) == 1
        assert sdk.metadata_calls == ["115-file"]
        assert server.body_ranges == [(0, len(CONTENT) - 1)]


@pytest.mark.parametrize("provider", ["aliyun", "baidu", "cloud189", "quark", "uc", "thunder"])
async def test_native_staged_sources_copy_once_and_preserve_original_and_115_delivery(tmp_path, monkeypatch, provider):
    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == provider)
    server = NativeHTTPFakeServer(case, deny_direct=True)
    sdk = NativePan115SDKBoundary(rapid_hit=case.has_sha1)
    async with native_app(tmp_path, monkeypatch, server, sdk) as (admin, runtime):
        await configure_and_list(admin, case)
        tasks = await finish(admin, runtime, await submit_file(admin, case))
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert server.copies == 1
        resources = await runtime.store.list_temp_resources(provider=provider)
        assert len(resources) == 1 and resources[0].cleanup_status == "done"
        assert server.deleted
        assert case.source_ref not in server.deleted
        assert "115-file" in sdk.targets
        if provider == "aliyun":
            assert not server.folders
        assert tasks[0].spool_path is None


async def test_native_restart_after_verified_receipt_checks_target_without_redelivery(tmp_path, monkeypatch):
    from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch

    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115SDKBoundary(rapid_hit=False)
    db_path = tmp_path / "runtime.db"
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "success"
        task_id = tasks[0].task_id
        # Simulate a crash after durable target receipt, before terminal status commit.
        await runtime.store.update_task(task_id, TransferTaskPatch(status=TaskStatus.UPLOADING))
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert sdk.upload_calls == 1 and len(sdk.rapid_calls) == 1
        assert sdk.metadata_calls == ["115-file", "115-file"]
        assert server.body_ranges == [(0, len(CONTENT) - 1)]


async def _bind_oss_checkpoint(sdk, runtime):
    async def checkpoint():
        tasks, _ = await runtime.store.list_tasks(limit=5, cursor=None, status=None)
        assert len(tasks) == 1
        return json.loads(tasks[0].upload_checkpoint_json)

    sdk.checkpoint_reader = checkpoint


async def test_native_oss_interrupted_part_resumes_remote_parts_without_source_network(tmp_path, monkeypatch):
    from tests.integration.netdisk_rapid_powerlist_fake_support import NativePan115OSSBoundary

    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115OSSBoundary(interrupt_part=True)
    sdk.install(monkeypatch)
    db_path = tmp_path / "runtime.db"
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await _bind_oss_checkpoint(sdk, runtime)
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "failed"
        assert tasks[0].error_code == "TARGET_UPLOAD_INTERRUPTED"
        saved = json.loads(tasks[0].upload_checkpoint_json)
        assert saved["upload_id"] == "synthetic-upload-id"
        assert saved["object_key"] == "synthetic-object"
        assert saved["completion_requested"] is False
        assert sdk.parts == [{"PartNumber": 1, "Size": 100 * 1024, "ETag": "synthetic-1"}]
        task_id = tasks[0].task_id
    source_calls = len(server.requests)
    server.revoked = True
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await _bind_oss_checkpoint(sdk, runtime)
        retry = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/retry")
        assert retry.status_code == 202, retry.text
        tasks = await finish(admin, runtime, retry.json()["data"])
        assert tasks[0].status.value == "success", (tasks[0].error_code, tasks[0].error_message)
        assert sdk.multipart_inits == 1 and sdk.part_list_calls == 1 and sdk.completion_calls == 1
        assert [offset for offset, content in sdk.part_bytes] == [0, 100 * 1024]
        assert b"".join(content for offset, content in sdk.part_bytes) == CONTENT
        assert len(sdk.upload_init_calls) == 1 and len(sdk.rapid_calls) == 1
        assert sdk.metadata_calls == ["115-file"]
        assert server.body_ranges == [(0, len(CONTENT) - 1)]
        assert len(server.requests) == source_calls


async def test_native_oss_lost_completion_receipt_stays_unknown_without_recompletion(tmp_path, monkeypatch):
    from tests.integration.netdisk_rapid_powerlist_fake_support import NativePan115OSSBoundary

    case = next(case for case in NATIVE_RUNTIME_CASES if case.provider == "pan123")
    server = NativeHTTPFakeServer(case)
    sdk = NativePan115OSSBoundary(lose_complete=True)
    sdk.install(monkeypatch)
    db_path = tmp_path / "runtime.db"
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await _bind_oss_checkpoint(sdk, runtime)
        await configure_and_list(admin, case)
        receipts = await submit_file(admin, case)
        tasks = await finish(admin, runtime, receipts)
        assert tasks[0].status.value == "failed"
        assert tasks[0].error_code == "TARGET_UPLOAD_OUTCOME_UNKNOWN"
        checkpoint = json.loads(tasks[0].upload_checkpoint_json)
        assert checkpoint["completion_requested"] is True and checkpoint["target_file_id"] is None
        assert tasks[0].spool_path is not None
        task_id = tasks[0].task_id
        assert sdk.completion_calls == 1
    source_calls = len(server.requests)
    server.revoked = True
    async with native_app(tmp_path, monkeypatch, server, sdk, store=PersistentNetdiskRapidStore(db_path)) as (admin, runtime):
        await _bind_oss_checkpoint(sdk, runtime)
        retry = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/retry")
        assert retry.status_code == 202, retry.text
        tasks = await finish(admin, runtime, retry.json()["data"])
        assert tasks[0].status.value == "failed"
        assert tasks[0].error_code == "TARGET_UPLOAD_OUTCOME_UNKNOWN"
        assert sdk.completion_calls == 1 and sdk.multipart_inits == 1 and sdk.part_list_calls == 0
        assert len(sdk.upload_init_calls) == 1 and len(sdk.rapid_calls) == 1
        assert len(server.requests) == source_calls
        assert server.body_ranges == [(0, len(CONTENT) - 1)]
        assert "115-file" in sdk.targets
        assert sdk.metadata_calls == []
