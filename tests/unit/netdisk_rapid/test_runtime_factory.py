from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from services.netdisk_rapid import runtime_factory as runtime_factory_module
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.provider_execution_gate import ProviderExecutionGate
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory, _cleanup_loop
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def runtime_settings() -> SimpleNamespace:
    return SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        CLOUD115_COOKIE="cookie",
    )


async def build_runtime_components():
    store = AsyncInMemoryNetdiskRapidStore()
    factory = NetdiskRapidRuntimeFactory(settings=runtime_settings(), store=store)
    return await factory._build_runtime_components(store, runtime_factory_module.build_runtime_config(factory.settings))


async def test_runtime_graph_registers_quark_credential_bridge() -> None:
    components = await build_runtime_components()

    resolver = components.runner.ingest_executor.source_resolver._fallback_resolver

    assert "quark_share" in resolver.provider_bridges
    assert resolver.provider_bridges["quark_share"].__class__.__name__ == "QuarkShareBridge"


async def test_runtime_graph_wires_unified_openlist_ingest_components() -> None:
    components = await build_runtime_components()

    runner = components.runner
    ingest = runner.ingest_executor
    source_resolver = ingest.source_resolver
    fallback = source_resolver._fallback_resolver
    transfer_executor = ingest.transfer_executor
    openlist_api = components.openlist_adapter.api_client

    assert not hasattr(runner, "usecase")
    assert not hasattr(runner, "move_executor")
    assert source_resolver._store is runner.store
    assert source_resolver._openlist_adapter is components.openlist_adapter
    assert source_resolver._capability_gateway is components.capability_gateway
    assert fallback.dynamic_manager.capability_gateway is components.capability_gateway
    assert transfer_executor._store is runner.store
    assert transfer_executor._openlist_api is openlist_api
    assert transfer_executor._target_resolver._openlist_api is openlist_api
    assert transfer_executor._transfer_client._http_client is openlist_api.http_client
    assert ingest.cleaner._store is runner.store
    assert fallback.provider_bridges["quark_share"].provider_name == "quark_share"
    assert fallback.provider_bridges["uc_share"].provider_name == "uc_share"


async def test_runtime_graph_builds_a_fresh_guangya_execution_gate() -> None:
    first = await build_runtime_components()
    second = await build_runtime_components()

    first_gate = first.runner.ingest_executor.execution_gate
    second_gate = second.runner.ingest_executor.execution_gate

    assert isinstance(first_gate, ProviderExecutionGate)
    assert first_gate is not second_gate
    assert set(first_gate._semaphores) == {"guangya_share"}
    assert first_gate._semaphores["guangya_share"]._value == 1


async def test_runtime_graph_does_not_register_115_as_a_rapid_source() -> None:
    components = await build_runtime_components()

    lister = components.share_lister

    assert lister is not None
    assert not hasattr(lister, "native_listers")
    assert set(lister.provider_bridges) == {"quark_share", "uc_share"}
    assert lister.dynamic_manager.__class__.__name__ == "DynamicOpenListStorageManager"


async def test_runtime_graph_registers_uc_credential_bridge() -> None:
    components = await build_runtime_components()

    resolver = components.runner.ingest_executor.source_resolver._fallback_resolver

    assert "uc_share" in resolver.provider_bridges
    assert resolver.provider_bridges["uc_share"].__class__.__name__ == "QuarkShareBridge"
    assert resolver.provider_bridges["uc_share"].provider_name == "uc_share"
    assert resolver.provider_bridges["uc_share"].quark_client.product == "UCBrowser"


async def test_runtime_graph_routes_123_through_stock_dynamic_storage_gateway() -> None:
    components = await build_runtime_components()

    resolver = components.runner.ingest_executor.source_resolver._fallback_resolver

    assert resolver.adapter.dynamic_storage_gateway.__class__.__name__ == "StockOpenListShareStorageGateway"
    assert "123_share" not in resolver.provider_bridges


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


async def test_runtime_factory_realtime_push_respects_string_false_websocket_setting():
    store = AsyncInMemoryNetdiskRapidStore()

    runtime_factory_module._wire_realtime_push(store, SimpleNamespace(WEBSOCKET_ENABLED="false"))

    assert store.on_task_change is None


async def test_runtime_factory_treats_nonnumeric_batch_max_concurrency_as_default():
    app = FastAPI()
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, NETDISK_RAPID_BATCH_MAX_CONCURRENCY="abc")
    factory = NetdiskRapidRuntimeFactory(settings=settings)

    runtime = await factory.startup(app)

    assert runtime is not None
    assert runtime.task_service.global_options.batch_max_concurrency == 2

    await factory.shutdown(app)


async def test_runtime_factory_treats_boolean_integer_settings_as_defaults():
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_BATCH_MAX_CONCURRENCY=True,
        NETDISK_RAPID_CLEANUP_BATCH_SIZE=True,
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings)

    runtime = await factory.startup(app)
    try:
        config = runtime_factory_module.build_runtime_config(settings)
        components = await factory._build_runtime_components(AsyncInMemoryNetdiskRapidStore(), config)

        assert runtime is not None
        assert runtime.task_service.global_options.batch_max_concurrency == 2
        assert components.cleanup_service.batch_size == 20
    finally:
        await factory.shutdown(app)


async def test_runtime_factory_treats_nonnumeric_cleanup_interval_as_default(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS="abc")
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)

    assert runtime is not None
    assert runtime.cleanup_task is not None

    await factory.shutdown(app)


async def test_runtime_factory_default_enabled_without_openlist_starts_and_openlist_task_fails_source_transport(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE="cookie",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    receipt = await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal")
    await runtime.worker.join()

    task = await runtime.store.get_task(receipt.task_id)
    assert task.status.value == "failed"
    assert task.error_code == "SOURCE_TRANSPORT_NOT_CONFIGURED"

    await factory.shutdown(app)


async def test_runtime_factory_quark_probe_failure_reports_missing_openlist_transport(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE="cookie",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    try:
        receipt = await runtime.facade.submit_share(
            raw_url="https://pan.quark.cn/s/qid",
            password=None,
            target_cid="0",
            target_type="115_normal",
        )
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        attempts = await runtime.store.list_attempts(receipt.task_id)

        assert task is not None
        assert task.status.value == "failed"
        assert task.error_code == "SOURCE_TRANSPORT_NOT_CONFIGURED"
        assert [attempt.error_code for attempt in attempts if attempt.error_code is not None] == ["SOURCE_TRANSPORT_NOT_CONFIGURED"]
    finally:
        await factory.shutdown(app)


async def test_runtime_factory_treats_boolean_target_credentials_as_missing():
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE=True,
        CLOUD115_OPEN_ACCESS_TOKEN=True,
        CLOUD115_OPEN_REFRESH_TOKEN=True,
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=AsyncInMemoryNetdiskRapidStore())

    runtime = await factory.startup(app)
    try:
        config = runtime_factory_module.build_runtime_config(settings)

        assert runtime is not None
        targets = runtime.worker.usecase.ingest_executor.rapid_executor._targets
        assert targets["115_normal"].__class__.__name__ == "_DisabledRapidTarget"
        assert targets["115_open"].__class__.__name__ == "_DisabledRapidTarget"
        assert runtime_factory_module._has_any_runtime_transport(settings, config) is False
    finally:
        await factory.shutdown(app)


async def test_runtime_factory_reports_unreachable_openlist_before_target_fallback(tmp_path):
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        CLOUD115_COOKIE="",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))

    runtime = await factory.startup(app)
    try:
        receipt = await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal")
        await runtime.worker.join()

        task = await runtime.store.get_task(receipt.task_id)
        assert task.status.value == "failed"
        assert task.error_code == "OPENLIST_API_FAILED"
    finally:
        await factory.shutdown(app)


async def test_runtime_factory_runtime_graph_uses_current_shared_http_client_after_reload(monkeypatch):
    class _Response:
        def __init__(self, path: str) -> None:
            self.path = path

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"code": 200, "data": {"name": "item", "path": self.path, "size": 1}}

    class _Http:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = False
            self.posts: list[tuple[str, dict[str, object]]] = []

        def post(self, url: str, json: dict[str, object], **_kwargs: Any) -> _Response:
            if self.closed:
                raise AssertionError(f"closed client used: {self.name}")
            self.posts.append((url, json))
            return _Response(str(json.get("path") or ""))

    first = _Http("first")
    second = _Http("second")
    calls = 0

    async def _get_http_client() -> _Http:
        nonlocal calls
        calls += 1
        return first if not first.closed else second

    monkeypatch.setattr(runtime_factory_module, "get_http_client", _get_http_client)

    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=AsyncInMemoryNetdiskRapidStore())
    config = runtime_factory_module.build_runtime_config(settings)
    components = await factory._build_runtime_components(AsyncInMemoryNetdiskRapidStore(), config)
    api_client = components.openlist_adapter.api_client

    await api_client.get_path_item("/first.mkv")
    first.closed = True
    await api_client.get_path_item("/second.mkv")

    assert first.posts[-1][1]["path"] == "/first.mkv"
    assert second.posts[-1][1]["path"] == "/second.mkv"
    assert calls >= 2


async def test_runtime_factory_treats_nonnumeric_temp_resource_ttl_as_default():
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS="abc")
    factory = NetdiskRapidRuntimeFactory(settings=settings)
    config = runtime_factory_module.build_runtime_config(settings)

    components = await factory._build_runtime_components(AsyncInMemoryNetdiskRapidStore(), config)

    assert components.cleanup_service is not None


async def test_runtime_factory_treats_nonnumeric_cleanup_batch_size_as_default():
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, NETDISK_RAPID_CLEANUP_BATCH_SIZE="abc")
    factory = NetdiskRapidRuntimeFactory(settings=settings)
    config = runtime_factory_module.build_runtime_config(settings)

    components = await factory._build_runtime_components(AsyncInMemoryNetdiskRapidStore(), config)

    assert components.cleanup_service is not None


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
