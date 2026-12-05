import pytest

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore


def test_cookie_for_another_account_is_rejected():
    from integrations.media_workflows.credentials import assert_same_principal

    with pytest.raises(MediaWorkflowError) as exc:
        assert_same_principal("account-a-digest", "account-b-digest")
    assert exc.value.code == "ACCOUNT_IDENTITY_CHANGED"


@pytest.mark.asyncio
async def test_hot_reload_revalidates_and_never_reassigns_existing_binding(tmp_path):
    from integrations.media_workflows.pan115_drive import Pan115Drive
    from services.media_workflows.stores.library import LibraryStore

    class Client:
        def __init__(self, cookie):
            self.cookie = cookie
            self.closed = False
            self.checks = 0

        async def user_my_info(self, *, async_):
            self.checks += 1
            return {"state": True, "data": {"user_id": self.cookie.split(":")[0]}}

        async def close(self):
            self.closed = True

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    store = LibraryStore(db, JobStore(db))
    clients = []
    current = "581302467:first"

    def factory(cookie):
        client = Client(cookie)
        clients.append(client)
        return client

    drive = Pan115Drive(store, cookie_reader=lambda: current, client_factory=factory, min_interval_seconds=0)
    try:
        first = await drive.verify_default_binding()
        binding_id = first.binding_id
        assert await drive.verify_binding(binding_id) == first.principal_digest
        assert clients[0].checks == 1

        current = "581302467:updated"
        assert (await drive.stat(binding_id, "0")).is_dir
        fresh = await store.binding(binding_id)
        assert fresh.credential_revision == 2
        assert clients[0].closed

        current = "456:different"
        with pytest.raises(MediaWorkflowError, match="账号") as exc:
            await drive.stat(binding_id, "0")
        assert exc.value.code == "ACCOUNT_IDENTITY_CHANGED"
        assert (await store.binding(binding_id)).state == "identity_changed"
        assert (await store.default_binding()).principal_digest == first.principal_digest
        assert clients[1].closed and clients[2].closed
        # binding_id 是随机十六进制，账号 ID 取 9 位数字，不会被随机 ID 偶然包含
        assert "581302467" not in repr(fresh) and "updated" not in repr(fresh)

        current = "581302467:updated"
        assert (await drive.verify_default_binding()).binding_id == binding_id
        assert (await store.binding(binding_id)).credential_revision == 2
    finally:
        await drive.close()
        await db.close()


@pytest.mark.asyncio
async def test_admin_library_routes_verify_binding_and_launch_idempotent_scan(tmp_path):
    from types import SimpleNamespace

    import httpx
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_media_library import router
    from application.usecases.media_workflows.library import LibraryCommands
    from integrations.media_workflows.pan115_drive import Pan115Drive
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.stores.idempotency import IdempotencyStore
    from services.media_workflows.stores.library import LibraryStore

    checks = 0

    async def identity(**kwargs):
        nonlocal checks
        checks += 1
        return {"state": True, "data": {"user_id": "123"}}

    async def files(payload, **kwargs):
        return {
            "state": True,
            "path": [{"cid": "0"}],
            "offset": 0,
            "count": 1,
            "data": [{"fid": 101, "cid": 0, "n": "movie.mkv", "s": 110, "pc": "fixture-pickcode"}],
        }

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    jobs = JobStore(db)
    store = LibraryStore(db, jobs)
    drive = Pan115Drive(
        store,
        cookie_reader=lambda: "fixture-cookie",
        client_factory=lambda _: SimpleNamespace(user_my_info=identity, fs_files=files),
        min_interval_seconds=0,
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "tester"
    app.state.media_workflows = SimpleNamespace(
        require_ready=lambda: None,
        backend_instance_id="native:sdk-fixture",
        library_commands=LibraryCommands(store, drive, jobs, IdempotencyStore(db, vault)),
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.test") as client:
            invalid = await client.post("/api/media/bindings/verify", json={"cookie": "forbidden"}, headers={"Idempotency-Key": "invalid"})
            assert invalid.status_code == 422
            verify = await client.post("/api/media/bindings/verify", json={}, headers={"Idempotency-Key": "bind"})
            assert verify.status_code == 200
            replay = await client.post("/api/media/bindings/verify", json={}, headers={"Idempotency-Key": "bind"})
            assert replay.json()["data"] == verify.json()["data"] and checks == 1
            binding_id = verify.json()["data"]["binding_id"]
            view = await client.get("/api/media/directories", params={"binding_id": binding_id, "parent_id": "0"})
            assert view.status_code == 200 and view.json()["data"]["items"][0]["file_id"] == "101"
            assert "fixture-pickcode" not in view.text
            body = {"binding_id": binding_id, "root_id": "0", "recursive": False}
            first = await client.post("/api/media/scans", json=body, headers={"Idempotency-Key": "scan"})
            second = await client.post("/api/media/scans", json=body, headers={"Idempotency-Key": "scan"})
            assert first.status_code == 202 and second.status_code == 202
            assert first.json()["data"] == second.json()["data"]
    finally:
        await drive.close()
        await db.close()
