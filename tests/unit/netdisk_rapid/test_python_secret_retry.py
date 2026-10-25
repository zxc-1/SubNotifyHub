from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing, TaskStatus
from services.netdisk_rapid.native.models import SourceLocator, SourceRoot
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class UnavailableSource:
    provider_id = "pan123"

    def __init__(self):
        self.passwords = []

    async def list_share(self, share, *, parent_ref, access_secret):
        return RapidShareListing((RapidShareEntry("original.bin", 4, False, "original"),), 1)

    async def resolve_root(self, share, *, access_secret):
        return SourceRoot(SourceLocator(self.provider_id, share.share_id, "original", "/original.bin"), False)

    async def resolve(self, task, credential, access_secret):
        self.passwords.append(access_secret.password)
        raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "synthetic source unavailable")


@pytest.mark.parametrize("persistent", [False, True])
async def test_admin_failed_source_keeps_secret_for_retry_after_restart(tmp_path, persistent):
    database = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(database) if persistent else AsyncInMemoryNetdiskRapidStore()
    source = UnavailableSource()
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, CLOUD115_COOKIE="UID=synthetic", WEBSOCKET_ENABLED=False)

    async def start(store):
        app = FastAPI()
        app.state.settings = settings
        app.include_router(router)
        app.dependency_overrides[get_admin_user] = lambda: {"username": "synthetic-admin"}
        runtime = await NetdiskRapidRuntimeFactory(
            settings=settings, store=store, source_registry=NativeProviderRegistry((source,)), spool_root=tmp_path / "spool"
        ).startup(app)
        return app, runtime

    app, runtime = await start(store)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://admin.test") as admin:
            listing = await admin.post("/api/netdisk-rapid/shares/list", json={"raw_url": "https://www.123pan.com/s/share", "password": "synthetic-password"})
            assert listing.status_code == 200
            response = await admin.post(
                "/api/netdisk-rapid/shares/selection",
                json={"raw_url": "https://www.123pan.com/s/share", "password": "synthetic-password", "refs": ["original"], "target_cid": "100"},
            )
            assert response.status_code == 202, response.text
            task_id = response.json()["data"][0]["task_id"]
            await asyncio.wait_for(runtime.worker.join(), timeout=5)
            task = await store.get_task(task_id)
            assert task.status is TaskStatus.FAILED
            assert task.error_code == "NATIVE_PROVIDER_UPSTREAM_FAILED"
            async with runtime.task_service.task_secret_service.lease(
                secret_ref=task.source_secret_ref, owner_type="task", owner_id=task_id, provider_id="pan123"
            ) as secret:
                assert secret.password == "synthetic-password"
    finally:
        await runtime.shutdown()

    restarted_store = PersistentNetdiskRapidStore(database) if persistent else store
    app, runtime = await start(restarted_store)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://admin.test") as admin:
            response = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/retry")
            assert response.status_code == 202
            await asyncio.wait_for(runtime.worker.join(), timeout=5)
            task = await restarted_store.get_task(task_id)
            assert task.run_no == 2 and task.error_code == "NATIVE_PROVIDER_UPSTREAM_FAILED"
            assert source.passwords == ["synthetic-password", "synthetic-password"]
            cancelled = await admin.post(f"/api/netdisk-rapid/tasks/{task_id}/cancel")
            assert cancelled.status_code == 200
    finally:
        await runtime.shutdown()


@pytest.mark.parametrize("persistent", [False, True])
async def test_cancel_secret_release_cannot_delete_a_concurrent_retry_secret(tmp_path, persistent):
    from datetime import UTC, datetime, timedelta

    from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.models import MaterialMode, SourceStage, TransferMode, TransferTaskRecord
    from services.netdisk_rapid.native.native_only import NativeOnlyRouteExecutor
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store)
    secrets = TaskSecretService(store=credentials)
    now = datetime.now(UTC)
    ref = await secrets.put(
        owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("synthetic-password"), expires_at=now + timedelta(hours=1)
    )
    task = await store.create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "123_share",
            "original",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.CANCELLED,
            now,
            now,
            route_mode="native_only",
            source_secret_ref=ref,
            source_password_required=True,
        )
    )
    started, proceed = asyncio.Event(), asyncio.Event()
    original_get = credentials._get

    async def blocking_get(kind, key):
        value = await original_get(kind, key)
        if kind == "task_secret" and asyncio.current_task().get_name() == "old-cancel-release":
            started.set()
            await proceed.wait()
        return value

    async def release_task(task):
        pass

    async def enqueue_task(task_id):
        pass

    credentials._get = blocking_get
    executor = NativeOnlyRouteExecutor(native_executor=SimpleNamespace(store=store, release_task=release_task), task_secret_service=secrets)
    service = NetdiskRapidTaskService(store=store, worker=SimpleNamespace(enqueue_task=enqueue_task), task_secret_service=secrets)
    service.native_only = True
    releasing = asyncio.create_task(executor.release_task(task), name="old-cancel-release")
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        await service.retry_task(task.task_id)
        proceed.set()
        await releasing
        current = await store.get_task(task.task_id)
        assert current.status is TaskStatus.PENDING and current.run_no == 2
        assert current.source_secret_ref == ref
        async with secrets.lease(secret_ref=ref, owner_type="task", owner_id="task", provider_id="pan123") as secret:
            assert secret.password == "synthetic-password"
    finally:
        proceed.set()
        await asyncio.gather(releasing, return_exceptions=True)
