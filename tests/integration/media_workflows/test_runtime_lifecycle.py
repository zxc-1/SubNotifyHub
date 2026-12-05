import pytest


def test_boot_config_projection_and_lifecycle_order():
    from bootstrap.lifecycle_hooks import shutdown_hooks, startup_hooks
    from services.admin_config.field_registry import FIELD_REGISTRY, build_restart_required_env_keys
    from services.admin_config.schema import DEFAULT_EXPORT_CONFIG_FIELDS, DEFAULT_PUBLIC_CONFIG_FIELDS
    from settings.all import Settings

    fields = {"MEDIA_WORKFLOWS_ENABLED", "MEDIA_WORKFLOWS_DB_PATH", "MEDIA_SUBSCRIPTION_BACKEND", "MEDIA_STRM_ALLOWED_ROOTS"}
    s = Settings(_env_file=None)
    assert not s.MEDIA_WORKFLOWS_ENABLED and s.MEDIA_SUBSCRIPTION_BACKEND == "mediahelp"
    assert s.MEDIA_WORKFLOWS_DB_PATH == "/data/media_workflows/runtime.db" and not s.MEDIA_STRM_ALLOWED_ROOTS
    assert fields <= build_restart_required_env_keys()
    for group, entries in FIELD_REGISTRY.items():
        for key, field in entries.items():
            if field.env_key in fields:
                assert key in DEFAULT_EXPORT_CONFIG_FIELDS[group] and key in DEFAULT_PUBLIC_CONFIG_FIELDS[group]
    starts, stops = ([h.name for h in fn()] for fn in (startup_hooks, shutdown_hooks))
    assert starts.index("netdisk_rapid: startup") < starts.index("media_workflows: startup")
    assert stops.index("media_workflows: shutdown") < min(stops.index(k) for k in ("netdisk_rapid: shutdown", "worker: stop", "http_client: close"))


@pytest.mark.asyncio
async def test_missing_vault_and_restart_identity(tmp_path):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.migrations import apply_migrations
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "media.db"
    await apply_migrations(path)
    app = build_test_app(path, enabled=True)
    runtime = app.state.media_workflows
    async with app.router.lifespan_context(app):
        assert runtime.reason == "MEDIA_KEY_MISSING" and not runtime.workers
        assert not path.with_name("keyring.json").exists()
    MediaSecretVault.initialize(path)
    async with app.router.lifespan_context(app):
        assert runtime.ready and runtime.backend_instance_id.startswith("native:")
        instance = runtime.backend_instance_id
    assert runtime.db is None
    async with app.router.lifespan_context(app):
        assert runtime.ready and runtime.backend_instance_id == instance


@pytest.mark.asyncio
async def test_ready_runtime_excludes_offline_maintenance_until_stopped(tmp_path):
    from domain.media_workflows.errors import MediaWorkflowError
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows.jobs.retention import offline_maintenance_guard
    from services.media_workflows.migrations import apply_migrations
    from tests.media_workflows_support import build_test_app

    db = tmp_path / "maintenance.db"
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    app = build_test_app(db, enabled=True)
    async with app.router.lifespan_context(app):
        with pytest.raises(MediaWorkflowError) as active, offline_maintenance_guard(db):
            pytest.fail("Offline maintenance entered a running media database")
        assert active.value.code == "MEDIA_RUNTIME_ACTIVE"
    with offline_maintenance_guard(db):
        async with app.router.lifespan_context(app):
            assert app.state.media_workflows.reason == "MEDIA_RUNTIME_ACTIVE"
