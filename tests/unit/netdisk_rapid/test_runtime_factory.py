from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory

pytestmark = pytest.mark.asyncio


async def test_runtime_factory_disabled_does_not_attach_runtime():
    app = FastAPI()
    factory = NetdiskRapidRuntimeFactory(settings=SimpleNamespace(NETDISK_RAPID_ENABLED=False))

    runtime = await factory.startup(app)

    assert runtime is None
    assert not hasattr(app.state, "netdisk_rapid")


async def test_runtime_factory_enabled_attaches_singleton_and_shutdown_stops():
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings)

    runtime = await factory.startup(app)
    again = await factory.startup(app)

    assert runtime is again
    assert app.state.netdisk_rapid is runtime
    assert runtime.worker.accepting is True

    await factory.shutdown(app)
    assert runtime.worker.accepting is False
