from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from services.netdisk_rapid import runtime_factory as runtime_factory_module
from services.netdisk_rapid.options import RapidOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory, _cleanup_loop, _RuntimeUploadFallback
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadFallbackUploader, UploadSession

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

    resolver = components.runner.usecase.openlist_fallback

    assert "quark_share" in resolver.provider_bridges
    assert resolver.provider_bridges["quark_share"].__class__.__name__ == "QuarkShareBridge"


async def test_runtime_graph_wires_owned_move_with_shared_openlist_and_bridges() -> None:
    components = await build_runtime_components()

    runner = components.runner
    move_executor = runner.move_executor
    fallback = runner.usecase.openlist_fallback
    openlist_api = components.openlist_adapter.api_client

    assert move_executor is not None
    assert move_executor._store is runner.store
    assert move_executor._openlist_adapter is components.openlist_adapter
    assert move_executor._openlist_api is openlist_api
    assert move_executor._target_resolver._openlist_api is openlist_api
    assert move_executor._move_client._http_client is openlist_api.http_client
    assert move_executor._provider_bridges["quark_share"] is fallback.provider_bridges["quark_share"]
    assert move_executor._provider_bridges["uc_share"] is fallback.provider_bridges["uc_share"]


async def test_runtime_graph_wires_share_lister_across_three_mechanisms() -> None:
    components = await build_runtime_components()

    lister = components.share_lister

    assert lister is not None
    assert "115_share" in lister.native_listers
    assert lister.native_listers["115_share"].__class__.__name__ == "_RuntimePan115ShareInspectClient"
    assert set(lister.provider_bridges) == {"quark_share", "uc_share"}
    assert lister.dynamic_manager.__class__.__name__ == "DynamicOpenListStorageManager"


async def test_runtime_graph_registers_uc_credential_bridge() -> None:
    components = await build_runtime_components()

    resolver = components.runner.usecase.openlist_fallback

    assert "uc_share" in resolver.provider_bridges
    assert resolver.provider_bridges["uc_share"].__class__.__name__ == "QuarkShareBridge"
    assert resolver.provider_bridges["uc_share"].provider_name == "uc_share"
    assert resolver.provider_bridges["uc_share"].quark_client.product == "UCBrowser"


async def test_runtime_graph_routes_123_through_stock_dynamic_storage_gateway() -> None:
    components = await build_runtime_components()

    resolver = components.runner.usecase.openlist_fallback

    assert resolver.adapter.dynamic_storage_gateway.__class__.__name__ == "StockOpenListShareStorageGateway"
    assert "123_share" not in resolver.provider_bridges


async def test_runtime_graph_wires_confirmation_gate_settings_into_global_options() -> None:
    app = FastAPI()
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        CLOUD115_COOKIE="cookie",
        NETDISK_RAPID_SINGLE_CONFIRM_MAX_BYTES=4096,
        NETDISK_RAPID_UPLOAD_FALLBACK_CONFIRM=True,
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=AsyncInMemoryNetdiskRapidStore())

    runtime = await factory.startup(app)
    try:
        global_options = runtime.task_service.global_options
        # 确认点 A（软阈值）与确认点 B（上传兜底确认）都必须从 settings 接线进 global_options，
        # 否则闸门恒关（确认点 B 曾因漏接线在生产中完全失效）。
        assert global_options.single_confirm_max_bytes == 4096
        assert global_options.upload_fallback_confirm is True
    finally:
        await factory.shutdown(app)


async def test_runtime_graph_confirmation_gate_settings_default_off() -> None:
    app = FastAPI()
    factory = NetdiskRapidRuntimeFactory(settings=runtime_settings(), store=AsyncInMemoryNetdiskRapidStore())

    runtime = await factory.startup(app)
    try:
        global_options = runtime.task_service.global_options

        assert global_options.single_confirm_max_bytes == 0
        assert global_options.upload_fallback_confirm is False
    finally:
        await factory.shutdown(app)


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
    receipt = await runtime.facade.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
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
            options=RapidOptions(),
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
        assert runtime.worker.usecase.target_configured == {"115_normal": False, "115_open": False}
        assert runtime_factory_module._has_any_runtime_transport(settings, config) is False
    finally:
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


async def test_runtime_factory_wires_normal_115_fallback_to_direct_sdk_upload_strategy():
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=True,
        NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=1024,
        CLOUD115_COOKIE="UID=secret",
    )
    factory = NetdiskRapidRuntimeFactory(settings=settings, store=AsyncInMemoryNetdiskRapidStore())

    components = await factory._build_runtime_components(factory._store, runtime_factory_module.build_runtime_config(settings))
    target = components.runner.usecase.uploader._target_strategies["115_normal"]

    assert callable(target.upload_file)


async def test_runtime_upload_fallback_preserves_negative_file_size_for_uploader_validation():
    class Reader:
        async def read_range(self, offset: int, length: int) -> bytes:
            return b""

    class Target:
        def __init__(self) -> None:
            self.started: list[UploadFallbackRequest] = []
            self.completed: list[UploadSession] = []

        async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
            self.started.append(request)
            return UploadSession(upload_id="upload-1")

        async def upload_chunk(self, session: UploadSession, chunk) -> None:
            raise AssertionError("negative size must not upload chunks")

        async def complete_upload(self, session: UploadSession):
            self.completed.append(session)
            return runtime_factory_module.RapidUploadResult(True, "target-file", 1, False)

        async def abort_upload(self, session: UploadSession) -> None:
            return None

    target = Target()
    fallback = _RuntimeUploadFallback({"115_open": target})

    result = await fallback.upload("source-1", Reader(), "0", file_name="a.mkv", file_size=-1, target_type="115_open")

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []


async def test_runtime_upload_fallback_preserves_boolean_file_size_for_uploader_validation():
    class Reader:
        async def read_range(self, offset: int, length: int) -> bytes:
            return b""

    class Target:
        def __init__(self) -> None:
            self.started: list[UploadFallbackRequest] = []
            self.completed: list[UploadSession] = []

        async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
            self.started.append(request)
            return UploadSession(upload_id="upload-1")

        async def upload_chunk(self, session: UploadSession, chunk) -> None:
            raise AssertionError("boolean size must not upload chunks")

        async def complete_upload(self, session: UploadSession):
            self.completed.append(session)
            return runtime_factory_module.RapidUploadResult(True, "target-file", 1, False)

        async def abort_upload(self, session: UploadSession) -> None:
            return None

    target = Target()
    fallback = _RuntimeUploadFallback({"115_open": target})

    result = await fallback.upload("source-1", Reader(), "0", file_name="a.mkv", file_size=False, target_type="115_open")

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []


async def test_runtime_upload_fallback_preserves_noninteger_file_size_for_uploader_validation():
    class Reader:
        def __init__(self, data: bytes) -> None:
            self.data = data

        async def read_range(self, offset: int, length: int) -> bytes:
            return self.data[offset : offset + length]

    class Target:
        def __init__(self) -> None:
            self.started: list[UploadFallbackRequest] = []
            self.completed: list[UploadSession] = []
            self.chunks: list[bytes] = []

        async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
            self.started.append(request)
            return UploadSession(upload_id="upload-1")

        async def upload_chunk(self, session: UploadSession, chunk) -> None:
            self.chunks.append(chunk.data)

        async def complete_upload(self, session: UploadSession):
            self.completed.append(session)
            return runtime_factory_module.RapidUploadResult(True, "target-file", 1, False)

        async def abort_upload(self, session: UploadSession) -> None:
            return None

    target = Target()
    fallback = _RuntimeUploadFallback({"115_open": target})

    result = await fallback.upload("source-1", Reader(b"abcdef"), "0", file_name="a.mkv", file_size="6", target_type="115_open")

    assert result.success is False
    assert result.error_code == "UPLOAD_FALLBACK_FAILED"
    assert "file_size" in (result.error_message or "")
    assert target.started == []
    assert target.completed == []
    assert target.chunks == []


async def test_runtime_upload_fallback_forwards_chunk_progress():
    class Reader:
        async def read_range(self, offset: int, length: int) -> bytes:
            return b"abcdef"[offset : offset + length]

    class Target:
        async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
            return UploadSession(upload_id="upload-1")

        async def upload_chunk(self, session: UploadSession, chunk) -> None:
            return None

        async def complete_upload(self, session: UploadSession):
            return runtime_factory_module.RapidUploadResult(True, "target-file", 1, False)

        async def abort_upload(self, session: UploadSession) -> None:
            return None

    fallback = _RuntimeUploadFallback({"115_open": Target()})
    fallback._uploader = UploadFallbackUploader(chunk_size=3)
    updates: list[tuple[int, int]] = []

    async def progress_sink(done: int, total: int) -> None:
        updates.append((done, total))

    result = await fallback.upload(
        "source-1",
        Reader(),
        "0",
        file_name="a.mkv",
        file_size=6,
        target_type="115_open",
        progress_sink=progress_sink,
    )

    assert result.success is True
    assert updates == [(3, 6), (6, 6)]


async def test_pan115_inspect_client_lists_all_entries_of_one_level(monkeypatch) -> None:
    import integrations.share115 as share115_pkg
    from services.netdisk_rapid.runtime_factory import _RuntimePan115ShareInspectClient

    class FakeShare115Client:
        def __init__(self, *, cookie: str) -> None:
            self.cookie = cookie

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc) -> None:
            return None

        async def snap(self, *, share_code: str, receive_code: str | None, cid: int, offset: int, limit: int):
            # 一次性返回本层全部三项（一个目录 + 两个文件），乱序以验证排序。
            return {
                "data": {
                    "list": [
                        {"n": "b.mkv", "s": 200, "fid": "fb"},
                        {"n": "season1", "fid": "ds", "cid": "0", "s": 0},
                        {"n": "a.mkv", "s": 100, "fid": "fa"},
                    ]
                }
            }

    monkeypatch.setattr(share115_pkg, "Share115Client", FakeShare115Client)

    client = _RuntimePan115ShareInspectClient(cookie="cookie")
    listing = await client.list_share_entries("swn123", "abcd", cid="0")

    names = [entry.name for entry in listing.entries]
    assert names == ["a.mkv", "b.mkv", "season1"]
    assert listing.total == 3
    by_name = {entry.name: entry for entry in listing.entries}
    assert by_name["season1"].is_dir is True
    assert by_name["season1"].ref == "ds"
    assert by_name["a.mkv"].ref == "fa"
    assert by_name["a.mkv"].size == 100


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
