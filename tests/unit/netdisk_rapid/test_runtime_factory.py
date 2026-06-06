from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from services.netdisk_rapid.options import RapidOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory, _cleanup_loop
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


async def test_runtime_factory_disabled_does_not_attach_runtime():
    app = FastAPI()
    factory = NetdiskRapidRuntimeFactory(settings=SimpleNamespace(NETDISK_RAPID_ENABLED=False))

    runtime = await factory.startup(app)

    assert runtime is None
    assert not hasattr(app.state, "netdisk_rapid")


async def test_runtime_factory_enabled_attaches_singleton_and_shutdown_stops(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    again = await factory.startup(app)

    assert runtime is again
    assert app.state.netdisk_rapid is runtime
    assert runtime.worker.accepting is True
    assert runtime.batch_worker is not None
    assert runtime.batch_worker.accepting is True
    assert runtime.cleanup_task is not None

    await factory.shutdown(app)
    assert runtime.worker.accepting is False
    assert runtime.batch_worker.accepting is False
    assert runtime.cleanup_task.done() is True
    assert getattr(app.state, "netdisk_rapid", None) is None

    restarted = await factory.startup(app)
    assert restarted is not runtime
    assert restarted.worker.accepting is True
    await factory.shutdown(app)


async def test_runtime_factory_default_enabled_without_any_transport_uses_ephemeral_runtime():
    app = FastAPI()
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    factory = NetdiskRapidRuntimeFactory(settings=settings)

    runtime = await factory.startup(app)

    assert runtime is not None
    assert type(runtime.store) is AsyncInMemoryNetdiskRapidStore
    assert runtime.cleanup_task is None
    assert app.state.netdisk_rapid is runtime

    await factory.shutdown(app)


async def test_runtime_factory_default_enabled_without_openlist_starts_and_openlist_task_fails_source_transport(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE="cookie",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    receipt = await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await runtime.worker.join()

    task = await runtime.store.get_task(receipt.task_id)
    assert task.status.value == "failed"
    assert task.error_code == "SOURCE_TRANSPORT_NOT_CONFIGURED"

    await factory.shutdown(app)


async def test_runtime_factory_default_runner_does_not_leave_submitted_task_pending_when_target_missing(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        CLOUD115_COOKIE="",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    receipt = await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await runtime.worker.join()

    task = await runtime.store.get_task(receipt.task_id)
    assert task.status.value == "failed"
    assert task.error_code == "TARGET_TRANSPORT_NOT_CONFIGURED"

    await factory.shutdown(app)


async def test_runtime_factory_configures_115open_upload_fallback_and_native_probe(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=True,
        NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=1024,
        CLOUD115_COOKIE="cookie",
        CLOUD115_OPEN_ACCESS_TOKEN="open-access",
        CLOUD115_OPEN_REFRESH_TOKEN="open-refresh",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    runner = runtime.worker.usecase
    usecase = runner.usecase

    assert runner.target_configured["115_open"] is True
    assert usecase.uploader.__class__.__name__ == "_RuntimeUploadFallback"
    assert "115_share" in usecase.native_registry._probes

    await factory.shutdown(app)


async def test_cleanup_loop_cancel_waits_for_inflight_cleanup():
    class SlowCleanup:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.finished = False
            self.cancelled = False

        async def run_once(self, _now) -> int:  # type: ignore[no-untyped-def]
            self.started.set()
            try:
                await asyncio.sleep(0.01)
                self.finished = True
                return 0
            except asyncio.CancelledError:
                self.cancelled = True
                raise

    cleanup = SlowCleanup()
    task = asyncio.create_task(_cleanup_loop(cleanup, interval_seconds=60))
    await cleanup.started.wait()

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert cleanup.finished is True
    assert cleanup.cancelled is False
