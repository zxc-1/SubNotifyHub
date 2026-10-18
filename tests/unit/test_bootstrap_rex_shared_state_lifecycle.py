import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI

import bootstrap.bootstrap_lifespan as lifespan_module
import bootstrap.lifecycle_hooks as hooks
import forward_bridge.state as state_module
from bootstrap.hooks import Hook
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge import routes
from forward_bridge.state import ForwardState
from rex_bridge.main import build_rex_app


def isolated_parent_lifespan(monkeypatch, tmp_path):
    startup = [hook for hook in hooks.startup_hooks() if hook.name == "rex_bridge: state start"]
    shutdown = [hook for hook in hooks.shutdown_hooks() if hook.name == "rex_bridge: state stop"]
    assert len(startup) == len(shutdown) == 1
    assert startup[0].critical is True
    assert shutdown[0].critical is False
    monkeypatch.setattr(lifespan_module, "startup_hooks", lambda: startup)
    monkeypatch.setattr(lifespan_module, "shutdown_hooks", lambda: shutdown)
    return lifespan_module.build_lifespan(
        settings=SimpleNamespace(),
        poster_cache_dir=tmp_path,
        recent_store_path=tmp_path / "recent.json",
        store_max=1,
        display_max=1,
        api_max=1,
    )


@pytest.fixture
def shared_state(monkeypatch):
    kv = AsyncMemoryKVStore()
    state = ForwardState()
    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    monkeypatch.setattr(state_module, "get_forward_pending_heartbeat_sec", lambda: 1)
    monkeypatch.setattr(routes, "_STATE", state)
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("mounted", [True, False])
async def test_parent_lifespan_owns_one_shared_state(monkeypatch, tmp_path, shared_state, mounted):
    start = AsyncMock(wraps=shared_state.start)
    stop = AsyncMock(wraps=shared_state.shutdown)
    monkeypatch.setattr(shared_state, "start", start)
    monkeypatch.setattr(shared_state, "shutdown", stop)
    lifespan = isolated_parent_lifespan(monkeypatch, tmp_path)
    app = FastAPI(lifespan=lifespan)
    app.mount("/forward", routes.app)
    if mounted:
        app.mount("/rex", build_rex_app())
        app.state.rex_shared_state = shared_state
    tick = None
    async with lifespan(app):
        if mounted:
            start.assert_awaited_once()
            tick = shared_state._tick_task
            assert tick is not None and not tick.done()
            assert app.state.bootstrap_bag.rex_shared_state is shared_state
            await hooks._init_rex_shared_state(app, app.state.bootstrap_bag)
            start.assert_awaited_once()
        else:
            start.assert_not_awaited()
    if mounted:
        stop.assert_awaited_once()
        assert tick.done() and shared_state._tick_task is None
    else:
        stop.assert_not_awaited()
    assert app.state.bootstrap_bag.rex_shared_state is None


@pytest.mark.asyncio
async def test_partial_state_start_is_cleaned_by_parent_failure_path(monkeypatch, tmp_path, shared_state):
    real_start = shared_state.start
    ticks = []

    async def start_then_fail():
        await real_start()
        ticks.append(shared_state._tick_task)
        raise RuntimeError("test state start failure")

    monkeypatch.setattr(shared_state, "start", AsyncMock(side_effect=start_then_fail))
    stop = AsyncMock(wraps=shared_state.shutdown)
    monkeypatch.setattr(shared_state, "shutdown", stop)
    lifespan = isolated_parent_lifespan(monkeypatch, tmp_path)
    app = FastAPI(lifespan=lifespan)
    app.state.rex_shared_state = shared_state
    with pytest.raises(RuntimeError, match="test state start failure"):
        async with lifespan(app):
            pytest.fail("a critical state start failure must abort startup")
    stop.assert_awaited_once()
    assert app.state.bootstrap_bag.rex_shared_state is None
    assert shared_state._tick_task is None
    assert len(ticks) == 1
    assert ticks[0] is not None
    assert ticks[0].done()
    assert app.state.startup_report["failed_critical"] == "rex_bridge: state start"


@pytest.mark.asyncio
async def test_parent_waits_for_state_task_cleanup_before_worker_and_http_close(monkeypatch, tmp_path, shared_state):
    started = {name: asyncio.Event() for name in ("tick", "job")}
    cleanup_started = {name: asyncio.Event() for name in started}
    cleanup_release = asyncio.Event()
    events = []

    async def background(name):
        try:
            started[name].set()
            await asyncio.Event().wait()
        finally:
            cleanup_started[name].set()
            await cleanup_release.wait()
            # Cleanup must be able to reacquire the shared lock while shutdown waits.
            await shared_state.clear_pending((1399, 1))
            events.append(f"{name}: cleaned")

    async def stop_worker(_app, _bag):
        events.append("worker: stopped")

    async def close_http(_app, _bag):
        events.append("http: closed")

    monkeypatch.setattr(shared_state, "_tick_loop", lambda: background("tick"))
    lifespan = isolated_parent_lifespan(monkeypatch, tmp_path)
    lifespan_module.shutdown_hooks().extend([Hook("worker: stop", stop_worker), Hook("http_client: close", close_http)])
    app = FastAPI(lifespan=lifespan)
    app.state.rex_shared_state = shared_state
    context = lifespan(app)
    await context.__aenter__()
    tick = shared_state._tick_task
    job = asyncio.create_task(background("job"))
    await shared_state.register_task((1399, 1), "sub", job)
    await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started.values())), timeout=2)
    closing = asyncio.create_task(context.__aexit__(None, None, None))
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in cleanup_started.values())), timeout=2)
        assert not closing.done(), "parent shutdown returned before background cleanup completed"
        assert events == []
        cleanup_release.set()
        await asyncio.wait_for(closing, timeout=2)
        assert tick.done() and job.done()
        assert set(events[:2]) == {"tick: cleaned", "job: cleaned"}
        assert events[2:] == ["worker: stopped", "http: closed"]
        assert app.state.bootstrap_bag.rex_shared_state is None
        assert await state_module.get_kv_store_async().get_json("forward:pending:v1") == {"items": []}
    finally:
        cleanup_release.set()
        await asyncio.wait_for(asyncio.gather(closing, tick, job, return_exceptions=True), timeout=2)


@pytest.mark.asyncio
async def test_shutdown_clears_ownership_even_when_state_stop_fails():
    state = SimpleNamespace(shutdown=AsyncMock(side_effect=RuntimeError("test state stop failure")))
    bag = SimpleNamespace(rex_shared_state=state)
    with pytest.raises(RuntimeError, match="test state stop failure"):
        await hooks._shutdown_rex_shared_state(FastAPI(), bag)
    state.shutdown.assert_awaited_once()
    assert bag.rex_shared_state is None


def test_shared_state_hook_order_and_titles():
    startup = hooks.startup_hooks()
    startup_names = [hook.name for hook in startup]
    start_index = startup_names.index("rex_bridge: state start")
    assert start_index == startup_names.index("forward_bridge: enqueue") + 1
    assert startup[start_index].title == "启动共享订阅状态"
    shutdown = hooks.shutdown_hooks()
    shutdown_names = [hook.name for hook in shutdown]
    stop_index = shutdown_names.index("rex_bridge: state stop")
    assert stop_index < shutdown_names.index("worker: stop")
    assert stop_index < shutdown_names.index("http_client: close")
    assert shutdown[stop_index].title == "停止共享订阅状态"
