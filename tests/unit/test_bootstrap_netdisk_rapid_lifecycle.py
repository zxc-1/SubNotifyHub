from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from bootstrap.lifecycle_hooks import _init_netdisk_rapid_runtime, _shutdown_netdisk_rapid_runtime, shutdown_hooks, startup_hooks

pytestmark = pytest.mark.asyncio


async def test_bootstrap_hooks_register_netdisk_runtime_after_core_context_before_shutdown_registry():
    startup_names = [hook.name for hook in startup_hooks()]
    shutdown_names = [hook.name for hook in shutdown_hooks()]

    assert "netdisk_rapid: startup" in startup_names
    assert startup_names.index("core_context: wire") < startup_names.index("netdisk_rapid: startup")
    assert "netdisk_rapid: shutdown" in shutdown_names
    assert shutdown_names.index("netdisk_rapid: shutdown") < shutdown_names.index("task_registry: shutdown")


async def test_bootstrap_init_and_shutdown_are_noop_when_disabled():
    app = FastAPI()
    bag = SimpleNamespace(settings=SimpleNamespace(NETDISK_RAPID_ENABLED=False), task_registry=None)

    await _init_netdisk_rapid_runtime(app, bag)
    assert not hasattr(app.state, "netdisk_rapid")
    await _shutdown_netdisk_rapid_runtime(app, bag)
