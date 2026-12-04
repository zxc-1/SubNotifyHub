import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from integrations.media_workflows import pan115_drive
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
async def test_drive_consumes_saved_pacing_immediately_and_after_reopen(tmp_path, monkeypatch):
    clock, calls = 100.0, []

    async def sleep(seconds):
        nonlocal clock
        clock += seconds

    async def user_my_info(**kwargs):
        calls.append(("info", clock))
        return {"state": True, "data": {"user_id": "123"}}

    async def fs_files(payload, **kwargs):
        calls.append(("directory", clock))
        return {"state": True, "cid": "0", "offset": payload["offset"], "count": 0, "data": []}

    async def fs_rename_app(payload, **kwargs):
        nonlocal clock
        clock += 0.25
        calls.append(("rename-finished", clock))
        return {"state": True}

    async def fs_file(file_id, **kwargs):
        calls.append(("stat", clock))
        return {"state": True, "data": {"fid": file_id, "cid": "0", "n": "Renamed.mkv", "s": 100}}

    monkeypatch.setattr(pan115_drive, "asyncio", SimpleNamespace(Lock=asyncio.Lock, sleep=sleep, get_running_loop=lambda: SimpleNamespace(time=lambda: clock)))

    sdk = SimpleNamespace(user_my_info=user_my_info, fs_files=fs_files, fs_rename_app=fs_rename_app, fs_file=fs_file)
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)

    @asynccontextmanager
    async def session():
        app = build_test_app(
            path,
            enabled=True,
            drive_factory=lambda store: pan115_drive.Pan115Drive(store, cookie_reader=lambda: "temporary-fixture", client_factory=lambda _: sdk),
        )
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client, app.state.media_workflows.drive

    pacing = {"delay_multiplier": 2, "path_lookup_seconds": 0.5, "rename_seconds": 0.75}
    async with session() as (client, drive):
        binding = (await drive.verify_default_binding()).binding_id
        await drive.list_page(binding, "0", None, 5)
        await drive.list_page(binding, "0", None, 5)
        assert calls[-1][1] - calls[-2][1] == pytest.approx(0.2)
        original = (await client.get("/api/media/config")).json()["data"]
        patch = {"expected_revision": original["revision"], "patch": {"pan115": pacing}}
        response = await client.patch("/api/media/config", headers={"Idempotency-Key": "pacing"}, json=patch)
        assert response.status_code == 200, response.text
        assert pacing.items() <= response.json()["data"]["values"]["pan115"].items()
        await drive.list_page(binding, "0", None, 5)
        assert calls[-1][1] - calls[-2][1] == pytest.approx(0.2)
        await drive.list_page(binding, "0", None, 5)
        assert calls[-1][1] - calls[-2][1] == pytest.approx(1.0)
        await drive.rename(binding, "1", "Renamed.mkv", "rename")
        assert [name for name, _ in calls[-3:]] == ["info", "rename-finished", "stat"]
        assert calls[-1][1] - calls[-2][1] == pytest.approx(1.5)
        invalid = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "invalid"},
            json={"expected_revision": response.json()["data"]["revision"], "patch": {"pan115": {"rename_seconds": -1}}},
        )
        assert invalid.status_code == 422, invalid.text

    async with session() as (client, drive):
        saved = (await client.get("/api/media/config")).json()["data"]["values"]["pan115"]
        assert pacing.items() <= saved.items()
        await drive.list_page(binding, "0", None, 5)
        await drive.list_page(binding, "0", None, 5)
        assert calls[-1][1] - calls[-2][1] == pytest.approx(1.0)
