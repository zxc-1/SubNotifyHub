from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from services.netdisk_rapid import runtime_factory as runtime_factory_module
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.native.executor import NativeRapidExecutor
from services.netdisk_rapid.native.native_only import NativeOnlyRouteExecutor
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory, _cleanup_loop
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio

PROVIDER_IDS = {"aliyun", "baidu", "cloud189", "guangya", "pan123", "pikpak", "quark", "thunder", "uc"}


class NoNetwork:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def request(self, *args: Any, **kwargs: Any):
        self.calls.append((args, kwargs))
        raise AssertionError("runtime contract must not contact a real service")

    get = post = put = patch = delete = head = request


def runtime_settings(**values: Any) -> SimpleNamespace:
    return SimpleNamespace(NETDISK_RAPID_ENABLED=True, CLOUD115_COOKIE="UID=synthetic", WEBSOCKET_ENABLED=False, **values)


@asynccontextmanager
async def running_runtime(tmp_path, *, settings=None, **options):
    app = FastAPI()
    factory = NetdiskRapidRuntimeFactory(
        settings=settings or runtime_settings(),
        store=options.pop("store", AsyncInMemoryNetdiskRapidStore()),
        http_client=options.pop("http_client", NoNetwork()),
        spool_root=tmp_path / "spool",
        **options,
    )
    runtime = await factory.startup(app)
    try:
        yield runtime, factory, app
    finally:
        await factory.shutdown(app)


async def test_runtime_graph_wires_native_executor_and_all_nine_providers(tmp_path) -> None:
    http = NoNetwork()
    async with running_runtime(tmp_path, http_client=http) as (runtime, _factory, _app):
        assert set(runtime.source_registry.provider_ids()) == PROVIDER_IDS
        assert runtime.source_registry.get("pan115") is None
        runner = runtime.worker.usecase
        assert isinstance(runner.ingest_executor, NativeOnlyRouteExecutor)
        executor = runner.ingest_executor.native_executor
        assert isinstance(executor, NativeRapidExecutor)
        assert executor is runtime.task_service.native_executor
        assert executor.source_registry is runtime.source_registry
        assert executor.store is runtime.store
        assert executor.credential_resolver is runtime.credentials
        assert executor.ordinary_upload_enabled is True
        assert runtime.task_service.native_only is True
        assert runtime.facade.task_service is runtime.task_service
        assert runtime.facade.legacy_openlist_frozen is True
        assert runtime.facade.share_lister.native_registry is runtime.source_registry
        assert runtime.facade.share_lister.provider_bridges == {}
        assert runtime.facade.share_lister.dynamic_manager is None
        assert runtime.batch_worker.coordinator.openlist_adapter is None
        assert not hasattr(runner.ingest_executor, "fallback_executor")
        assert not hasattr(runtime, "openlist_adapter")
        assert http.calls == []


async def test_runtime_shutdown_closes_login_after_stopping_recovery(tmp_path) -> None:
    closed = []
    recovery_started = asyncio.Event()

    async def recover() -> None:
        recovery_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.append("recovery")

    async def close_login() -> None:
        assert runtime.recovery_task.done()
        closed.append("login")

    async with running_runtime(tmp_path) as (runtime, _factory, _app):
        await runtime.worker.join()
        runtime.recovery_task = asyncio.create_task(recover())
        runtime.login = SimpleNamespace(close=close_login)
        await recovery_started.wait()

    assert closed == ["recovery", "login"]


async def test_runtime_graph_allocates_isolated_registry_and_credentials(tmp_path) -> None:
    async with running_runtime(tmp_path / "first") as (first, _factory, _app):
        async with running_runtime(tmp_path / "second") as (second, _factory2, _app2):
            assert first.source_registry is not second.source_registry
            assert first.source_registry.require("guangya") is not second.source_registry.require("guangya")
            assert first.credentials is not second.credentials
            assert first.task_service.native_executor.spool_store.root != second.task_service.native_executor.spool_store.root


async def test_runtime_factory_disabled_does_not_attach_runtime_or_read_transport(tmp_path) -> None:
    http = NoNetwork()
    async with running_runtime(tmp_path, settings=SimpleNamespace(NETDISK_RAPID_ENABLED=False), http_client=http) as (runtime, _factory, app):
        assert runtime is None
        assert not hasattr(app.state, "netdisk_rapid")
        assert http.calls == []


async def test_runtime_factory_enabled_singleton_shutdown_and_restart(tmp_path) -> None:
    async with running_runtime(tmp_path, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db")) as (runtime, factory, app):
        assert await factory.startup(app) is runtime
        assert app.state.netdisk_rapid is runtime
        assert runtime.worker.accepting is True
        assert runtime.batch_worker.accepting is True
        assert runtime.cleanup_task is not None
        await factory.shutdown(app)
        assert runtime.worker.accepting is False
        assert runtime.batch_worker.accepting is False
        assert runtime.cleanup_task.done() is True
        assert app.state.netdisk_rapid is None
        restarted = await factory.startup(app)
        assert restarted is not runtime
        assert restarted.worker.accepting is True
        assert app.state.netdisk_rapid is restarted


async def test_runtime_factory_defaults_to_persistent_store_without_transport(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("services.netdisk_rapid.persistent_store.resolve_file_with_data_fallback", lambda *_args, **_kwargs: (tmp_path / "runtime.db", False))
    async with running_runtime(tmp_path, settings=SimpleNamespace(), store=None) as (runtime, _factory, app):
        assert isinstance(runtime.store, PersistentNetdiskRapidStore)
        assert runtime.store._db_path == tmp_path / "runtime.db"
        assert runtime.cleanup_task is not None
        assert set(runtime.source_registry.provider_ids()) == PROVIDER_IDS
        assert app.state.netdisk_rapid is runtime


async def test_runtime_factory_realtime_push_respects_string_false_websocket_setting() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    runtime_factory_module._wire_realtime_push(store, SimpleNamespace(WEBSOCKET_ENABLED="false"))
    assert store.on_task_change is None


@pytest.mark.parametrize("invalid", ["abc", True])
async def test_runtime_factory_nonnumeric_and_boolean_integer_settings_use_defaults(tmp_path, invalid) -> None:
    settings = runtime_settings(
        NETDISK_RAPID_BATCH_MAX_CONCURRENCY=invalid,
        NETDISK_RAPID_CLEANUP_BATCH_SIZE=invalid,
        NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS=invalid,
        NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS=invalid,
        NETDISK_RAPID_SPOOL_MAX_BYTES=invalid,
        NETDISK_RAPID_SPOOL_MIN_FREE_BYTES=invalid,
    )
    async with running_runtime(tmp_path, settings=settings) as (runtime, _factory, _app):
        assert runtime.task_service.global_options.batch_max_concurrency == 2
        for provider_id in ("aliyun", "baidu", "cloud189", "guangya", "quark", "thunder", "uc"):
            assert runtime.source_registry.require(provider_id).temp_resource_ttl_seconds == 3600
        cleanup_context = runtime.cleanup_task.get_coro().cr_frame.f_locals
        assert cleanup_context["cleanup_service"].batch_size == 20
        assert cleanup_context["cleanup_service"].fallback_adapter is None
        assert cleanup_context["interval_seconds"] == 300
        spool = runtime.task_service.native_executor.spool_store
        assert spool.max_bytes == 100 * 1024**3
        assert spool.min_free_bytes == 1024**3


async def test_runtime_factory_never_reads_retired_openlist_configuration(tmp_path) -> None:
    class SettingsWithoutLegacyTransport:
        NETDISK_RAPID_ENABLED = True
        CLOUD115_COOKIE = "UID=synthetic"
        WEBSOCKET_ENABLED = False

        def __getattribute__(self, key: str):
            if "OPENLIST" in key:
                raise AssertionError(f"retired setting read: {key}")
            return super().__getattribute__(key)

    async with running_runtime(tmp_path, settings=SettingsWithoutLegacyTransport()) as (runtime, _factory, _app):
        capabilities = await runtime.facade.capability_gateway.get_capabilities(refresh=True)
        assert capabilities["mode"] == "native"
        assert len(capabilities["providers"]) == 9
        assert all(row["configured"] is False for row in capabilities["providers"])


async def test_runtime_factory_rejects_new_openlist_task_without_creating_record(tmp_path) -> None:
    async with running_runtime(tmp_path) as (runtime, _factory, _app):
        with pytest.raises(NetdiskRapidError) as error:
            await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal")
        assert error.value.code == "OPENLIST_RETIRED"
        assert await runtime.store.list_tasks(limit=50, cursor=None, status=None) == ((), None)


@pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.HASHING, TaskStatus.AWAITING_CONFIRMATION, TaskStatus.CANCEL_REQUESTED])
async def test_runtime_factory_does_not_automatically_replay_historical_tasks(tmp_path, status) -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    original = TransferTaskRecord(
        task_id="history-1",
        source_type="openlist_path",
        provider="openlist",
        source_identity="legacy:/Movie.mkv",
        source_path="/Movie.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.OPENLIST_MOVE,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.OPENLIST,
        status=status,
        created_at=now,
        updated_at=now,
    )
    await store.create_task(original)
    http = NoNetwork()
    async with running_runtime(tmp_path, store=store, http_client=http) as (runtime, _factory, _app):
        await runtime.worker.join()
        record = await store.get_task("history-1")
        assert record.status is status
        assert record.run_no == original.run_no
        assert await store.list_attempts("history-1") == ()
        assert http.calls == []
        with pytest.raises(NetdiskRapidError) as error:
            await runtime.facade.confirm_task("history-1")
        assert error.value.code == "OPENLIST_RETIRED"
        assert (await store.get_task("history-1")).status is status


async def test_runtime_factory_quark_missing_credentials_reports_native_error(tmp_path) -> None:
    async with running_runtime(tmp_path) as (runtime, _factory, _app):
        with pytest.raises(NetdiskRapidError) as error:
            await runtime.facade.probe_share(raw_url="https://pan.quark.cn/s/synthetic", password=None)
        assert error.value.code == "NATIVE_ACCOUNT_UNAVAILABLE"
        assert await runtime.store.list_tasks(limit=50, cursor=None, status=None) == ((), None)


@pytest.mark.parametrize("cookie", [True, False, None, ""])
async def test_runtime_factory_treats_boolean_or_absent_target_cookie_as_missing(tmp_path, cookie) -> None:
    settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True, CLOUD115_COOKIE=cookie, CLOUD115_OPEN_ACCESS_TOKEN=True, CLOUD115_OPEN_REFRESH_TOKEN=True)
    async with running_runtime(tmp_path, settings=settings) as (runtime, _factory, _app):
        with pytest.raises(NetdiskRapidError) as error:
            async with runtime.credentials.lease("pan115"):
                pytest.fail("non-text Cookie must not create usable target credentials")
        assert error.value.code == "TARGET_AUTH_MISSING"


async def test_runtime_factory_retains_configured_115_cookie_without_open_target(tmp_path) -> None:
    async with running_runtime(tmp_path) as (runtime, _factory, _app):
        async with runtime.credentials.lease("pan115") as credential:
            assert credential.values == {"cookie": "UID=synthetic"}
        with pytest.raises(NetdiskRapidError) as error:
            runtime_factory_module._build_target_writer("115_open", credential, object())
        assert error.value.code == "TARGET_TYPE_RETIRED"


async def test_runtime_factory_native_share_uses_latest_shared_http_client_after_reload(tmp_path, monkeypatch) -> None:
    class Http:
        def __init__(self, name: str):
            self.name = name
            self.closed = False
            self.calls: list[tuple[str, dict]] = []

        def get(self, url: str, **kwargs):
            assert not self.closed, "closed shared client was used"
            assert url == "https://yun.123pan.com/b/api/share/get"
            self.calls.append((url, kwargs))
            return {"code": 0, "data": {"InfoList": [{"FileId": "file-1", "FileName": f"{self.name}.mkv", "Size": 1, "Type": 0}], "Next": -1}}

    first, second = Http("first"), Http("second")
    gets = []

    async def get_current_client():
        current = second if first.closed else first
        gets.append(current)
        return current

    monkeypatch.setattr(runtime_factory_module, "get_http_client", get_current_client)
    async with running_runtime(tmp_path, http_client=runtime_factory_module._SharedHttpClientProxy()) as (runtime, _factory, _app):
        initial = await runtime.facade.probe_share(raw_url="https://123pan.com/s/synthetic", password=None)
        first.closed = True
        refreshed = await runtime.facade.probe_share(raw_url="https://123pan.com/s/synthetic", password=None)
        assert [entry.name for entry in initial.entries] == ["first.mkv"]
        assert [entry.name for entry in refreshed.entries] == ["second.mkv"]
        assert gets == [first, second]
        assert len(first.calls) == len(second.calls) == 1
        assert first.calls[0][1]["params"]["shareKey"] == second.calls[0][1]["params"]["shareKey"] == "synthetic"


async def test_cleanup_loop_cancel_waits_for_inflight_cleanup() -> None:
    class SlowCleanup:
        def __init__(self):
            self.started = asyncio.Event()
            self.finished = False
            self.cancelled = False

        async def run_once(self, _now):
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
    try:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert cleanup.finished is True
        assert cleanup.cancelled is False
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("persistent", [False, True])
async def test_runtime_restores_native_batches_after_multiple_pages_of_history(tmp_path, monkeypatch, persistent):
    from services.netdisk_rapid.batch_coordinator import BatchTransferCoordinator
    from services.netdisk_rapid.models import BatchExpansionStatus, BatchStatus, BatchTaskRecord

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    restored = []

    async def record_expansion(_self, batch_id):
        restored.append(batch_id)

    monkeypatch.setattr(BatchTransferCoordinator, "start", record_expansion)
    for index in range(1002):
        await store.create_batch(
            BatchTaskRecord(
                batch_id=f"batch-{index:04d}",
                status=BatchStatus.SUCCESS if index < 1000 else BatchStatus.PENDING,
                expansion_status=BatchExpansionStatus.COMPLETED if index < 1000 else BatchExpansionStatus.PENDING,
                target_type="115_normal",
                target_cid="0",
                source_path="/synthetic",
                created_at=now,
                updated_at=now,
                source_type="provider_share_directory",
                provider="123_share",
                route_mode="native_only",
            )
        )
    async with running_runtime(tmp_path, store=store) as (runtime, _factory, _app):
        await asyncio.wait_for(runtime.batch_worker.join(), timeout=2)
    assert restored == ["batch-1000", "batch-1001"]


@pytest.mark.parametrize("configured, expected", [(1, 1), (3, 3), (99, 8), (True, 2), ("invalid", 2)])
async def test_runtime_factory_applies_global_execution_limit(tmp_path, configured, expected):
    async with running_runtime(tmp_path, settings=runtime_settings(NETDISK_RAPID_BATCH_MAX_CONCURRENCY=configured)) as (runtime, _factory, _app):
        assert runtime.worker.max_concurrency == expected


async def test_startup_with_full_recovery_queue_does_not_wait_for_running_tasks(tmp_path):
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    class BlockedUsecase:
        async def run_task(self, task_id, _context):
            calls.append(task_id)
            started.set()
            await release.wait()

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    for index in range(103):
        await store.create_task(
            TransferTaskRecord(
                f"task-{index:03d}",
                "provider_share_entry",
                "123_share",
                "synthetic",
                "/entry",
                "115_normal",
                "0",
                TransferMode.REJECT,
                MaterialMode.REJECT,
                SourceStage.NATIVE,
                TaskStatus.PENDING,
                now,
                now,
                route_mode="native_only",
            )
        )
    factory = NetdiskRapidRuntimeFactory(
        settings=runtime_settings(), store=store, usecase=BlockedUsecase(), spool_root=tmp_path / "spool", http_client=NoNetwork()
    )
    app = FastAPI()
    startup = asyncio.create_task(factory.startup(app))
    try:
        await asyncio.wait_for(started.wait(), timeout=1)
        await asyncio.wait_for(asyncio.shield(startup), timeout=1)
        runtime = app.state.netdisk_rapid
        assert len(calls) == 2
        release.set()
        await asyncio.wait_for(runtime.worker.join(), timeout=2)
        assert len(calls) == 103
    finally:
        release.set()
        await asyncio.gather(startup, return_exceptions=True)
        await factory.shutdown(app)


async def test_cancelled_recovery_read_closes_connection_opened_before_await_returns(tmp_path, monkeypatch):
    from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
    from services.netdisk_rapid import persistent_store as store_module

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.list_tasks(limit=1, cursor=None, status=None)
    original_connect = store_module.aiosqlite.connect
    opening = asyncio.Event()
    release = asyncio.Event()
    connections = []

    async def delayed_connect(path):
        conn = await original_connect(path)
        connections.append(conn)
        opening.set()
        await release.wait()
        return conn

    monkeypatch.setattr(store_module.aiosqlite, "connect", delayed_connect)
    pending = asyncio.create_task(store.list_tasks(limit=1, cursor=None, status=None))
    try:
        await asyncio.wait_for(opening.wait(), timeout=1)
        pending.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert connections[0]._connection is None
        assert not connections[0].is_alive()
    finally:
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        for conn in connections:
            await close_aiosqlite_connection(conn)


@pytest.mark.parametrize("phase", ["open", "close"])
async def test_repeated_cancellation_waits_for_recovery_connection_cleanup(tmp_path, monkeypatch, phase):
    from services.netdisk_rapid import persistent_store as store_module

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.list_tasks(limit=1, cursor=None, status=None)
    original_connect = store_module.aiosqlite.connect
    original_close = store_module.close_aiosqlite_connection
    started = asyncio.Event()
    release = asyncio.Event()
    connections = []

    async def delayed_connect(path):
        conn = await original_connect(path)
        connections.append(conn)
        started.set()
        await release.wait()
        return conn

    async def delayed_close(conn):
        connections.append(conn)
        started.set()
        await release.wait()
        await original_close(conn)

    if phase == "open":
        monkeypatch.setattr(store_module.aiosqlite, "connect", delayed_connect)
    else:
        monkeypatch.setattr(store_module, "close_aiosqlite_connection", delayed_close)
    pending = asyncio.create_task(store.list_tasks(limit=1, cursor=None, status=None))
    try:
        await asyncio.wait_for(started.wait(), timeout=1)
        pending.cancel()
        await asyncio.sleep(0)
        pending.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(pending, timeout=1)
        assert connections[0]._connection is None
        assert not connections[0].is_alive()
    finally:
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        for conn in connections:
            await original_close(conn)
