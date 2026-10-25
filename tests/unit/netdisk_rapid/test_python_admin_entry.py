from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


async def runtime_app():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: {"username": "synthetic-admin"}
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, CLOUD115_COOKIE="UID=synthetic")
    runtime = await NetdiskRapidRuntimeFactory(settings=app.state.settings, store=AsyncInMemoryNetdiskRapidStore()).startup(app)
    return app, runtime


async def test_admin_capabilities_use_local_sources_without_openlist():
    app, runtime = await runtime_app()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            response = await client.get("/api/netdisk-rapid/capabilities")
        assert response.status_code == 200
        assert response.json()["data"]["mode"] == "native"
        assert len(response.json()["data"]["providers"]) == 9
    finally:
        await runtime.shutdown()


async def test_admin_source_credentials_are_write_only_and_probe_uses_same_chain():
    app, runtime = await runtime_app()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            configured = await client.put("/api/netdisk-rapid/sources/quark", json={"values": {"cookie": "__puus=synthetic-secret"}})
            assert configured.status_code == 200
            sources = await client.get("/api/netdisk-rapid/sources")
            assert sources.status_code == 200 and "synthetic-secret" not in sources.text
            assert next(row for row in sources.json()["data"]["items"] if row["provider_id"] == "quark")["configured"] is True
            retired = await client.post("/api/netdisk-rapid/capabilities/probe", json={"base_url": "http://127.0.0.1:1", "token": "synthetic"})
            assert retired.status_code == 410 and retired.json()["error"]["code"] == "OPENLIST_RETIRED"
    finally:
        await runtime.shutdown()


@pytest.mark.parametrize(
    "body,expected",
    [
        ({"source_type": "openlist_path", "path": "/a", "target_type": "115_normal", "target_cid": "100"}, "OPENLIST_RETIRED"),
        ({"source_type": "share_url", "raw_url": "https://123pan.com/s/synthetic", "target_type": "115_open", "target_cid": "100"}, "TARGET_TYPE_RETIRED"),
    ],
)
async def test_admin_rejects_retired_execution_before_creating_tasks(body, expected):
    app, runtime = await runtime_app()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            response = await client.post("/api/netdisk-rapid/tasks", json=body)
        assert response.status_code == 410
        assert response.json()["error"]["code"] == expected
        assert await runtime.store.list_tasks(limit=50, cursor=None, status=None) == ((), None)
    finally:
        await runtime.shutdown()


@pytest.mark.parametrize("damage,expected", [("missing", "CREDENTIAL_KEY_MISSING"), ("corrupt", "CREDENTIAL_DECRYPT_FAILED")])
async def test_admin_credential_key_failure_is_stable_and_never_replaces_ciphertext(tmp_path, damage, expected):
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

    database = tmp_path / "runtime.db"
    original = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    await original.configure_source("quark", {"cookie": "synthetic-secret"})
    original_row = await original._get("source_credential", "quark")
    keyfile = original.keyring.path
    if damage == "missing":
        keyfile.unlink()
    else:
        row = dict(original_row)
        row["tag"] = "AA=="
        await original._put("source_credential", "quark", row)
        original_row = row
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "synthetic-admin"
    restarted = RapidCredentialStore(PersistentNetdiskRapidStore(database))
    app.state.netdisk_rapid = SimpleNamespace(credentials=restarted)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://test") as client:
        response = await client.put("/api/netdisk-rapid/sources/quark", json={"values": {"cookie": "replacement-secret"}})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == expected
    assert "synthetic-secret" not in response.text and "replacement-secret" not in response.text
    assert await restarted._get("source_credential", "quark") == original_row
    if damage == "missing":
        assert not keyfile.exists()
