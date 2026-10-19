import asyncio

import pytest

import forward_bridge.state as state_module
from core.storage.blob_store import AsyncMemoryKVStore
from forward_bridge.state import ForwardState


@pytest.mark.asyncio
async def test_shutdown_does_not_cancel_or_wait_for_its_calling_task(monkeypatch):
    kv = AsyncMemoryKVStore()
    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    state = ForwardState()

    async def registered_caller():
        await state.register_task((1399, 1), "sub", asyncio.current_task())
        await state.shutdown()
        return "shutdown completed"

    caller = asyncio.create_task(registered_caller())
    assert await asyncio.wait_for(caller, timeout=2) == "shutdown completed"
    assert await kv.get_json("forward:pending:v1") == {"items": []}


def test_shutdown_does_not_await_a_task_from_a_different_loop(monkeypatch):
    kv = AsyncMemoryKVStore()
    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: kv)
    state = ForwardState()
    other_loop = asyncio.new_event_loop()

    async def parked():
        await asyncio.Event().wait()

    other_task = other_loop.create_task(parked())
    state._tasks[(1399, 1)] = other_task
    try:
        asyncio.run(state.shutdown())
        assert state._tasks == {}
    finally:
        other_task.cancel()
        other_loop.run_until_complete(asyncio.gather(other_task, return_exceptions=True))
        other_loop.close()
