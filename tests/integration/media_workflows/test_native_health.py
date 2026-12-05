from types import SimpleNamespace

import pytest

from application.usecases.subscription_entrypoints import clear_native_subscription_backend, set_native_subscription_backend
from core.services import dashboard_health
from services.forward.usecases import ForwardUsecase
from services.runtime.usecases import _sync_mediahelp_token


@pytest.mark.asyncio
async def test_native_health_and_token_reload_skip_mediahelp(monkeypatch):
    settings = SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND="native", FORWARD_BRIDGE_ENABLED=True, MEDIAHELP_TOKEN="old-fixture")
    backend = SimpleNamespace(backend_instance_id="native:test", ready=True)
    set_native_subscription_backend(backend)

    def forbidden(*args, **kwargs):
        pytest.fail("native health reached MediaHelp")

    async def neutral():
        return False, "not_configured", 0

    monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: settings)
    monkeypatch.setattr(dashboard_health, "get_settings", lambda: settings)
    monkeypatch.setattr(dashboard_health, "_check_mediahelp", forbidden)
    monkeypatch.setattr(dashboard_health, "_check_emby", neutral)
    monkeypatch.setattr(dashboard_health, "_check_cloud115", neutral)
    monkeypatch.setattr(dashboard_health, "_check_telegram", neutral)
    monkeypatch.setattr("forward_bridge.http_client.have_token", forbidden)
    monkeypatch.setattr("forward_bridge.http_client.set_mediahelp_token", forbidden)
    try:
        await _sync_mediahelp_token(settings, ["MEDIAHELP_TOKEN"], log=None)
        result = await dashboard_health.run_once(SimpleNamespace(state=SimpleNamespace()), emit_ws=False)
        assert result["services"]["media_runtime"]["backend_instance_id"] == "native:test"
        assert not result["services"]["mediahelp"]["configured"]
        status = ForwardUsecase().get_status()
        assert status.backend == "native" and status.bridge_ok and not status.mh_connected
    finally:
        clear_native_subscription_backend(backend)


@pytest.mark.asyncio
@pytest.mark.parametrize(("backend", "expected_status"), [("native", "skipped"), ("mediahelp", "ok")])
async def test_startup_only_initializes_mediahelp_auth_for_the_selected_backend(monkeypatch, backend, expected_status):
    from unittest.mock import Mock

    from fastapi import FastAPI

    from bootstrap.hooks import run_hooks
    from bootstrap.lifecycle_hooks import startup_hooks
    from forward_bridge import http_client

    settings = SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND=backend, MEDIAHELP_BASE="", MEDIAHELP_TOKEN="")
    initialize = Mock()
    monkeypatch.setattr(http_client, "init_mediahelp_runtime", initialize)
    hook = next(hook for hook in startup_hooks() if hook.name == "mediahelp runtime: init")
    app = FastAPI()
    await run_hooks(app, SimpleNamespace(settings=settings), [hook], phase="startup")
    assert app.state.startup_report["hooks"] == [{"phase": "startup", "name": hook.name, "critical": False, "status": expected_status}]
    if backend == "mediahelp":
        initialize.assert_called_once_with(load_disk=True, load_settings=True)
    else:
        initialize.assert_not_called()


@pytest.mark.parametrize("backend", ["native", "mediahelp"])
def test_bootstrap_context_only_binds_the_selected_authentication_state(monkeypatch, backend):
    from unittest.mock import Mock

    from fastapi import FastAPI

    from bootstrap import bootstrap_wiring as wiring
    from forward_bridge import auth_state

    settings = SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND=backend, MEDIAHELP_BASE="", MEDIAHELP_TOKEN="")
    state = auth_state.MediaHelpAuthState()
    lookup = Mock(return_value=state)
    bind = Mock()
    monkeypatch.setattr(auth_state, "get_mediahelp_state", lookup)
    monkeypatch.setattr(auth_state, "bind_mediahelp_state", bind)
    monkeypatch.setattr("ports.app_context._CTX_SINGLETON", None)
    monkeypatch.setattr(wiring, "_init_storage_adapters", lambda: (None, None))
    for name in (
        "_init_http_client",
        "_init_share115_gateway",
        "_init_tmdb_gateway",
        "_init_tmdb_matcher",
        "_init_webhook_outbox_shadow",
        "_register_share_resolver_repo_best_effort",
    ):
        monkeypatch.setattr(wiring, name, lambda **kwargs: None)

    app = FastAPI()
    ctx = wiring.build_context_and_expose(
        app=app,
        settings=settings,
        poster_cache=None,
        recent_store=None,
        deduper=None,
        notifier=None,
        worker=None,
        handler=None,
        on_sent=None,
        display_max=1,
        history=None,
    )
    assert app.state.ctx is ctx
    if backend == "mediahelp":
        lookup.assert_called_once_with()
        bind.assert_called_once_with(state)
        assert ctx.mediahelp_auth is state
    else:
        lookup.assert_not_called()
        bind.assert_not_called()
        assert getattr(ctx, "mediahelp_auth", None) is None
