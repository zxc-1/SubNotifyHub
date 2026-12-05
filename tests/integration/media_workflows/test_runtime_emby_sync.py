import asyncio

import httpx
import pytest

from application.usecases.media_workflows.emby_servers import EmbyServers
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio


async def test_sync_failures_are_visible_and_a_later_sync_recovers(media_client, monkeypatch):
    calls = []

    async def sync():
        calls.append(1)
        if len(calls) == 1:
            raise MediaWorkflowError("UPSTREAM_ERROR", "sensitive upstream detail")
        return [{"server_id": "one", "observed": 2}, {"server_id": "two", "error_code": "EMBY_UNREACHABLE"}]

    runtime = media_client.runtime
    monkeypatch.setattr(runtime.emby_servers, "sync_enabled_items", sync)
    await runtime.sync_emby_once()
    health = await runtime.health()
    assert health["emby_sync"]["error_code"] == "UPSTREAM_ERROR"
    assert "sensitive" not in str(health)
    await runtime.sync_emby_once()
    health = await runtime.health()
    assert health["emby_sync"]["error_code"] is None
    assert health["emby_sync"]["results"][1]["error_code"] == "EMBY_UNREACHABLE"
    assert health["emby_sync"]["last_tick_at"]


async def test_background_sync_does_not_block_scheduler_and_stops_before_database(tmp_path, monkeypatch):
    entered, exited = asyncio.Event(), asyncio.Event()

    async def sync(self):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            assert await self.db.fetchone("SELECT 1")
            exited.set()

    monkeypatch.setattr(EmbyServers, "sync_enabled_items", sync)
    path = tmp_path / "sync.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, background=True)
    runtime = app.state.media_workflows
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test"):
        await asyncio.wait_for(entered.wait(), 2)
        async with asyncio.timeout(2):
            while runtime.scheduler_last_tick is None:
                await asyncio.sleep(0)
        assert (await runtime.health())["emby_sync"]["active"] is True
    assert exited.is_set()
    assert runtime.emby_sync_task is None
