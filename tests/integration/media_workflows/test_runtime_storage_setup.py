"""服务启动原生运行时时自己准备库和密钥：没有就建，落后就先备份再升级；不用先跑迁移或密钥命令。"""

import json
import sqlite3
import stat
from contextlib import closing
from types import SimpleNamespace

import httpx
import pytest

from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows import migrations
from tests.media_workflows_support import add_test_migration, build_test_app

pytestmark = pytest.mark.asyncio


def _versions(path) -> list[int]:
    with closing(sqlite3.connect(path)) as conn:
        return [row[0] for row in conn.execute("SELECT version FROM mw_schema_versions ORDER BY version")]


async def test_first_start_creates_the_database_and_a_private_keyring(tmp_path):
    path = tmp_path / "media_workflows" / "runtime.db"
    app = build_test_app(path, enabled=True)
    runtime = app.state.media_workflows
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert runtime.ready, runtime.reason
        assert (await client.get("/api/media/config")).status_code == 200
        keyring = path.with_name("keyring.json")
        assert stat.S_IMODE(keyring.stat().st_mode) == 0o600
        assert _versions(path) == list(range(1, len(migrations.SCRIPTS) + 1))
        instance = runtime.backend_instance_id
    # 第一次建库不留备份；再启动用同一个库和密钥
    assert not (path.parent / "backups").exists()
    async with app.router.lifespan_context(app):
        assert runtime.ready and runtime.backend_instance_id == instance
    MediaSecretVault.open(path)


async def test_start_backs_up_an_older_database_with_its_keyring_then_upgrades_it(tmp_path, monkeypatch):
    path = tmp_path / "runtime.db"
    await migrations.apply_migrations(path)
    MediaSecretVault.initialize(path)
    keyring = path.with_name("keyring.json")
    key_id = json.loads(keyring.read_text())["active_key_id"]
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO mw_secrets VALUES('secret-1','share_access','{}',?,'owner',1,NULL)", (key_id,))
        conn.commit()
    before = len(migrations.SCRIPTS)
    add_test_migration(monkeypatch, tmp_path)
    app = build_test_app(path, enabled=True)
    async with app.router.lifespan_context(app):
        assert app.state.media_workflows.ready, app.state.media_workflows.reason
    assert _versions(path) == list(range(1, before + 2))
    (batch,) = (path.parent / "backups").iterdir()
    manifest = json.loads((batch / "manifest.json").read_text())
    assert (manifest["from_version"], manifest["to_version"]) == (before, before + 1)
    assert (batch / "keyring.json").read_bytes() == keyring.read_bytes()
    MediaSecretVault.open(batch / "runtime.db")
    # 已经是最新就不再备份
    async with app.router.lifespan_context(app):
        assert app.state.media_workflows.ready
    assert [entry.name for entry in (path.parent / "backups").iterdir()] == [batch.name]


async def test_stored_secrets_without_their_key_are_never_given_a_new_key(tmp_path):
    path = tmp_path / "runtime.db"
    await migrations.apply_migrations(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("INSERT INTO mw_secrets VALUES('secret-1','share_access','{}','lost-key','owner',1,NULL)")
        conn.commit()
    app = build_test_app(path, enabled=True)
    async with app.router.lifespan_context(app):
        assert app.state.media_workflows.reason == "MEDIA_KEY_MISSING"
        assert not app.state.media_workflows.workers
    assert not path.with_name("keyring.json").exists()


async def test_a_runtime_that_must_not_prepare_storage_only_checks_it(tmp_path):
    from services.media_workflows.runtime import MediaWorkflowsRuntime

    path = tmp_path / "runtime.db"
    settings = SimpleNamespace(MEDIA_WORKFLOWS_ENABLED=True, MEDIA_SUBSCRIPTION_BACKEND="mediahelp", MEDIA_WORKFLOWS_DB_PATH=str(path))
    runtime = MediaWorkflowsRuntime(settings, background=False, prepare_storage=False)
    await runtime.start()
    try:
        assert runtime.reason == "MEDIA_SCHEMA_REQUIRED"
    finally:
        await runtime.stop()
    assert not path.exists() and not path.with_name("keyring.json").exists()
