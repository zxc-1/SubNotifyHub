from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest_asyncio

import rex_bridge.service as service_module
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge import route_dependencies, routes, sub_cache
from forward_bridge import state as state_module
from forward_bridge.state import ForwardState
from rex_bridge.auth import RexBinding, RexSessions
from rex_bridge.service import RexService
from tests.helpers.mediahelp_login import patch_mediahelp_login


@pytest_asyncio.fixture
async def rex_env(monkeypatch):
    kv = AsyncMemoryKVStore()
    binding = RexBinding("sample-user", "http://mediahelp.test")
    state = ForwardState()
    cache = {
        1399: {
            "name": "Sample",
            "media_type": "tv",
            "year": "2011",
            "uuid": "sample-a",
            "selected_seasons": [1],
            "raw": {"username": "sample-user"},
        },
        1400: {"name": "Other", "uuid": "sample-b", "selected_seasons": [], "raw": {"username": "another-user"}},
        1410: {"name": "Legacy", "uuid": "sample-c", "selected_seasons": []},
    }
    upstream = SimpleNamespace(token="previous-upstream-token")

    async def save_upstream(username, password):
        # 只有保存这一步会改写共享的上游 token；光请求 MediaHelp 登录不会
        upstream.token = "updated-upstream-token"

    login = AsyncMock(return_value=True)

    def persist(**kwargs):
        return True

    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    monkeypatch.setattr(routes, "_STATE", state)
    monkeypatch.setattr(sub_cache, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock())
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: binding.base)
    monkeypatch.setattr(routes, "notify_mediahelp", AsyncMock())
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", persist)
    save = patch_mediahelp_login(monkeypatch, login, save=save_upstream)
    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(service_module, "session_ttl", lambda: 60)
    monkeypatch.setattr(routes, "get_forward_bridge_debug", lambda: False)
    sessions = RexSessions(lambda: kv)
    service = RexService(sessions, binding=lambda: binding, runtime_username=lambda: binding.username)
    try:
        yield SimpleNamespace(kv=kv, binding=binding, state=state, cache=cache, sessions=sessions, service=service, login=login, save=save, upstream=upstream)
    finally:
        await state.shutdown()
