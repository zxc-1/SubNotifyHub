from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI

from services.netdisk_rapid.facade import NetdiskRapidFacade
from services.netdisk_rapid.factory import build_runtime_config
from services.netdisk_rapid.options import RapidGlobalOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.worker import NetdiskRapidWorker


class _NoopRuntimeUsecase:
    async def run_task(self, task_id: str, context) -> None:
        return None


@dataclass
class NetdiskRapidRuntime:
    store: PersistentNetdiskRapidStore
    worker: NetdiskRapidWorker
    task_service: NetdiskRapidTaskService
    facade: NetdiskRapidFacade
    cleanup_task: asyncio.Task | None = None

    async def shutdown(self) -> None:
        await self.worker.stop_accepting()
        if self.cleanup_task is not None:
            self.cleanup_task.cancel()
            await asyncio.gather(self.cleanup_task, return_exceptions=True)
        await self.worker.drain_or_cancel()


class NetdiskRapidRuntimeFactory:
    def __init__(self, *, settings: Any, store: PersistentNetdiskRapidStore | None = None, usecase: Any | None = None) -> None:
        self.settings = settings
        self._store = store
        self._usecase = usecase
        self._runtime: NetdiskRapidRuntime | None = None

    async def startup(self, app: FastAPI, *, task_registry: Any | None = None) -> NetdiskRapidRuntime | None:
        config = build_runtime_config(self.settings)
        if not config.enabled:
            return None
        if self._runtime is not None:
            app.state.netdisk_rapid = self._runtime
            return self._runtime

        store = self._store or PersistentNetdiskRapidStore()
        worker = NetdiskRapidWorker(usecase=self._usecase or _NoopRuntimeUsecase())
        service = NetdiskRapidTaskService(
            store=store,
            worker=worker,
            global_options=RapidGlobalOptions(
                allow_hybrid_hash=config.allow_hybrid_hash,
                hybrid_max_bytes=config.hybrid_max_bytes,
                upload_fallback_enabled=config.upload_fallback_enabled,
                upload_fallback_max_bytes=config.upload_fallback_max_bytes,
                batch_max_concurrency=int(getattr(self.settings, "NETDISK_RAPID_BATCH_MAX_CONCURRENCY", 2) or 2),
            ),
        )
        runtime = NetdiskRapidRuntime(store=store, worker=worker, task_service=service, facade=NetdiskRapidFacade(service))
        await worker.start()
        await service.resume_pending_and_interrupted()
        self._runtime = runtime
        app.state.netdisk_rapid = runtime
        return runtime

    async def shutdown(self, app: FastAPI) -> None:
        runtime = self._runtime or getattr(app.state, "netdisk_rapid", None)
        if runtime is None:
            return
        await runtime.shutdown()
