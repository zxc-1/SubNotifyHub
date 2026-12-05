import asyncio
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

import bootstrap.bootstrap_app_factory as factory
import rex_bridge.main as rex_main
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge import config as forward_config
from forward_bridge import route_dependencies, routes, sub_cache
from rex_bridge.auth import RexBinding, RexSessions
from rex_bridge.service import RexService


@pytest.fixture
def mount_env(monkeypatch):
    monkeypatch.setattr(factory, "_run_startup_env_migrations", lambda: None)
    monkeypatch.setattr(factory, "_load_plugins_with_optional_policy", lambda **kwargs: [])
    monkeypatch.setattr(factory, "_get_or_create_admin_session_secret", lambda: "test-only-session-secret-for-mount")
    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "legacy-test-token")
    monkeypatch.setattr(sub_cache, "SUB_CACHE", {1399: {"name": "Sample", "selected_seasons": [1]}})
    # 同一个 worker 前面的用例刷新过缓存时会留下别的 MediaHelp 实例标识，对不上的话快照直接返回空，这里和其他缓存用例一样清掉
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock())
    kv = AsyncMemoryKVStore()
    binding = RexBinding("sample-user", "http://mediahelp.test")
    sessions = RexSessions(lambda: kv)
    service = RexService(sessions, binding=lambda: binding, runtime_username=lambda: binding.username)
    child = rex_main.build_rex_app(service=service)
    build = Mock(return_value=child)
    monkeypatch.setattr(rex_main, "build_rex_app", build)
    token = asyncio.run(sessions.issue(binding, ttl_sec=60))
    return SimpleNamespace(service=service, child=child, build=build, headers={"Authorization": "Bearer " + token})


def set_role(monkeypatch, role):
    monkeypatch.setattr(factory, "is_api_role", lambda: role in {"api", "all"})
    monkeypatch.setattr(factory, "is_worker_role", lambda: role in {"worker", "all"})


def test_real_parent_records_backend_cutovers_without_rex_requests(monkeypatch, mount_env):
    import bootstrap.lifecycle_hooks as lifecycle
    import rex_bridge.service as rex_service
    from bootstrap.hooks import run_hooks

    @asynccontextmanager
    async def session_lifespan(app):
        rex_hooks = [hook for hook in lifecycle.startup_hooks() if hook.name.startswith("rex_bridge:")]
        await run_hooks(app, SimpleNamespace(), rex_hooks, phase="startup")
        yield

    kv = mount_env.service.sessions.store_provider()
    binding = RexBinding("sample-user", "http://mediahelp.test")
    monkeypatch.setattr(routes._STATE, "start", AsyncMock())
    monkeypatch.setattr(factory, "build_lifespan", lambda **_: session_lifespan)
    set_role(monkeypatch, "api")

    def start_parent(native):
        monkeypatch.setattr(rex_service, "native_selected", lambda: native)
        mount_env.child.state.rex_service = RexService(RexSessions(lambda: kv), binding=lambda: binding, runtime_username=lambda: binding.username)
        return TestClient(factory.create_app())

    with start_parent(False):
        pass
    with start_parent(True):
        pass
    with start_parent(False) as client:
        assert client.get("/rex/api/v1/subscribe/user/sample-user", headers=mount_env.headers).status_code == 401


@pytest.mark.parametrize("role", ["api", "all", "worker"])
def test_real_factory_mount_roles_envelope_and_forward_compatibility(monkeypatch, mount_env, role):
    set_role(monkeypatch, role)
    app = factory.create_app()
    mounts = {getattr(route, "path", "") for route in app.routes}
    assert "/forward" in mounts
    assert ("/rex" in mounts) == (role in {"api", "all"})
    assert (getattr(app.state, "rex_shared_state", None) is routes._STATE) == (role in {"api", "all"})
    client = TestClient(app)
    try:
        if role == "worker":
            mount_env.build.assert_not_called()
            assert client.get("/rex/api/v1/subscribe/user/sample-user").status_code == 404
            return
        mount_env.build.assert_called_once_with()
        response = client.get("/rex/api/v1/subscribe/user/sample-user", headers=mount_env.headers)
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert isinstance(body["data"], list)
        assert body["data"][0]["tmdbid"] == 1399
        assert "ok" not in body
        assert response.headers["x-trace-id"]
        rejected = client.get("/rex/api/v1/subscribe/user/sample-user", headers={"X-Forward-Token": "legacy-test-token"})
        assert rejected.status_code == 401
        assert rejected.json()["success"] is False
        assert "ok" not in rejected.json()
        legacy = client.get("/forward/api/v1/subscribe/user/sample-user", headers={"X-Forward-Token": "legacy-test-token"})
        assert legacy.status_code == 200
        assert legacy.json()["ok"] is True
        assert isinstance(legacy.json()["data"]["items"], list)
        assert "success" not in legacy.json()
        assert client.get("/forward/api/v1/subscribe/user/sample-user", headers=mount_env.headers).status_code == 401
    finally:
        client.close()


def test_mount_requires_successfully_loaded_forward_module(monkeypatch, mount_env):
    set_role(monkeypatch, "api")
    monkeypatch.setitem(sys.modules, "forward_bridge.main", None)
    app = factory.create_app()
    mounts = {getattr(route, "path", "") for route in app.routes}
    assert "/forward" not in mounts
    assert "/rex" not in mounts
    assert getattr(app.state, "rex_shared_state", None) is None
    mount_env.build.assert_not_called()


def test_rex_build_failure_is_exposed(monkeypatch, mount_env):
    set_role(monkeypatch, "api")
    mount_env.build.side_effect = RuntimeError("test Rex build failure")
    with pytest.raises(RuntimeError, match="test Rex build failure"):
        factory.create_app()


@pytest.mark.parametrize("role", ["api", "all"])
def test_mounted_unhandled_failure_preserves_safe_rex_envelope(monkeypatch, mount_env, role):
    set_role(monkeypatch, role)
    marker = "test-only-private-request-and-exception-value"
    monkeypatch.setattr(mount_env.service, "subscribe", AsyncMock(side_effect=LookupError(marker)))
    app = factory.create_app()
    client = TestClient(app, raise_server_exceptions=False)
    try:
        response = client.post("/rex/api/v1/subscribe", headers=mount_env.headers, json={"tmdbid": "1399", "password": marker})
    finally:
        client.close()
    assert response.status_code == 500
    body = response.json()
    assert body["success"] is False
    assert body["message"] == "internal server error"
    assert body["code"] == "rex.internal"
    assert body["data"] is None
    assert "ok" not in body
    assert "error" not in body
    assert marker not in response.text
    mount_env.service.subscribe.assert_awaited_once()
