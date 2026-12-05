from contextlib import asynccontextmanager

import httpx
import pytest

from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
async def test_profile_creation_inherits_supported_defaults_and_freezes_them_across_reopen(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()

    @asynccontextmanager
    async def session():
        app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
            yield client, app.state.media_workflows

    async def save_defaults(client, defaults, key):
        config = (await client.get("/api/media/config")).json()["data"]
        response = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": key},
            json={
                "expected_revision": config["revision"],
                "patch": {"strm": defaults},
            },
        )
        assert response.status_code == 200, response.text

    async def create(client, key, body):
        response = await client.post("/api/media/strm-profiles", headers={"Idempotency-Key": key}, json=body)
        assert response.status_code == 201, response.text
        return response.json()["data"]

    defaults = {"base_url": "https://configured.example.test", "play_mode": "proxy", "min_file_size_bytes": 1234, "simple_naming": False}
    async with session() as (client, runtime):
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture:account")).binding_id
        body = {"name": "Inherited", "binding_id": binding, "cloud_root_id": "0", "output_root": str(tmp_path / "inherited")}
        await save_defaults(client, defaults, "defaults")
        inherited = await create(client, "inherited", body)
        assert {key: inherited[key] for key in defaults} == defaults
        explicit_defaults = {"base_url": "https://explicit.example.test", "play_mode": "auto", "min_file_size_bytes": 0}
        explicit_body = {**body, "name": "Explicit", "output_root": str(tmp_path / "explicit"), **explicit_defaults}
        explicit = await create(client, "explicit", explicit_body)
        assert {key: explicit[key] for key in explicit_defaults} == explicit_defaults
        later = {"base_url": "https://later.example.test", "play_mode": "redirect", "min_file_size_bytes": 9876, "simple_naming": True}
        await save_defaults(client, later, "later")

    async with session() as (client, runtime):
        saved = (await client.get("/api/media/strm-profiles/" + inherited["profile_id"])).json()["data"]
        assert {key: saved[key] for key in defaults} == defaults
        assert await create(client, "inherited", body) == inherited
        assert await create(client, "explicit", explicit_body) == explicit
        fresh = await create(client, "fresh", {**body, "name": "Latest", "output_root": str(tmp_path / "fresh")})
        assert {key: fresh[key] for key in later} == later
        assert (await client.get("/api/media/strm-profiles")).json()["data"]["total"] == 3
        await save_defaults(client, {"base_url": ""}, "missing-default")
        invalid = await client.post("/api/media/strm-profiles", headers={"Idempotency-Key": "missing"}, json={**body, "name": "Missing"})
        assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR", invalid.text
        assert (await client.get("/api/media/strm-profiles")).json()["data"]["total"] == 3
