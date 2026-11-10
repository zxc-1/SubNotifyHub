from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from core.bool_flags import parse_bool_flag
from core.http.clients import get_http_client
from services.netdisk_connections.task_secrets import TaskSecretService
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.batch_coordinator import BatchExpansionWorker, BatchTransferCoordinator
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.facade import NetdiskRapidFacade
from services.netdisk_rapid.factory import build_runtime_config
from services.netdisk_rapid.login.adapters import default_login_adapters
from services.netdisk_rapid.login.service import SourceLoginService
from services.netdisk_rapid.native.executor import NativeRapidExecutor
from services.netdisk_rapid.native.models import RouteSnapshot
from services.netdisk_rapid.native.native_only import NativeOnlyRouteExecutor
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.native.spool import SpoolStore
from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService
from services.netdisk_rapid.options import RapidGlobalOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.share_lister import RapidShareLister
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy, Pan115UploadWriter
from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.worker import NetdiskRapidWorker


@dataclass
class NetdiskRapidRuntime:
    store: Any
    worker: NetdiskRapidWorker
    task_service: NetdiskRapidTaskService
    facade: NetdiskRapidFacade
    batch_worker: BatchExpansionWorker | None = None
    cleanup_task: asyncio.Task | None = None
    credentials: RapidCredentialStore | None = None
    source_registry: NativeProviderRegistry | None = None
    recovery_task: asyncio.Task | None = None
    login: SourceLoginService | None = None

    async def shutdown(self) -> None:
        if self.recovery_task is not None:
            self.recovery_task.cancel()
            await asyncio.gather(self.recovery_task, return_exceptions=True)
        if self.login is not None:
            await self.login.close()
        if self.batch_worker is not None:
            await self.batch_worker.stop_accepting()
        if self.cleanup_task is not None:
            self.cleanup_task.cancel()
            await asyncio.gather(self.cleanup_task, return_exceptions=True)
        if self.batch_worker is not None:
            await self.batch_worker.drain_or_cancel()
        await self.worker.stop_accepting()
        await self.worker.drain_or_cancel()


class _SharedHttpClientProxy:
    def __getattr__(self, name: str):
        if name not in {"get", "post", "put", "patch", "delete", "head", "request", "stream"}:
            raise AttributeError(name)

        async def request(*args: Any, **kwargs: Any):
            client = await get_http_client()
            return await maybe_await(getattr(client, name)(*args, **kwargs))

        return request


class _NativeRouteResolver:
    def __init__(self, credentials: RapidCredentialStore):
        self.credentials = credentials

    async def snapshot_route(self, *, task_id, provider_id, requested_source_account_id, requested_target_account_id):
        del task_id
        from domain.netdisk_connections.enums import RouteMode

        source_id = await self.credentials.get_provider_default(provider_id)
        if requested_source_account_id is not None and requested_source_account_id != source_id:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "requested source account is unavailable")
        if requested_target_account_id not in (None, "pan115"):
            raise NetdiskRapidError("TARGET_AUTH_MISSING", "requested 115 target is unavailable")
        source = await self.credentials.get_account(source_id) if source_id else None
        return RouteSnapshot(
            provider_id, source_id, "pan115", RouteMode.NATIVE_ONLY, RouteMode.NATIVE_ONLY, 1, source.credential_revision if source else None, 1, 100, True
        )


@asynccontextmanager
async def _retired_creation_guard():
    yield False


class _NativeCapabilities:
    def __init__(self, credentials, login=None):
        self.credentials = credentials
        self.login = login

    async def get_capabilities(self, *, refresh=False):
        del refresh
        providers = await self.credentials.public_sources()
        for item in providers:
            item["login_methods"] = self.login.methods(item["provider_id"]) if self.login is not None else []
        return {"mode": "native", "checked_at": datetime.now(UTC), "providers": providers}


class NetdiskRapidRuntimeFactory:
    def __init__(
        self,
        *,
        settings: Any,
        store: Any | None = None,
        usecase: Any | None = None,
        source_registry: NativeProviderRegistry | None = None,
        target_writer_factory: Any | None = None,
        spool_root: str | Path | None = None,
        http_client: Any | None = None,
    ) -> None:
        self.settings = settings
        self._store = store
        self._usecase = usecase
        self._source_registry = source_registry
        self._target_writer_factory = target_writer_factory
        self._spool_root = spool_root
        self._http_client = http_client
        self._runtime: NetdiskRapidRuntime | None = None

    async def startup(self, app: FastAPI, *, task_registry: Any | None = None) -> NetdiskRapidRuntime | None:
        del task_registry
        config = build_runtime_config(self.settings)
        if not config.enabled:
            return None
        if self._runtime is not None:
            app.state.netdisk_rapid = self._runtime
            return self._runtime
        store = self._store if self._store is not None else PersistentNetdiskRapidStore()
        credentials = RapidCredentialStore(store, settings=self.settings)
        http_client = self._http_client or _SharedHttpClientProxy()
        registry = self._source_registry or _build_source_registry(http_client, credentials, store, self.settings)
        source_root = self._spool_root
        if source_root is None:
            db_path = getattr(store, "_db_path", None)
            if db_path is not None:
                source_root = Path(db_path).parent / "spool"
            else:
                from core.data_paths import resolve_file_with_data_fallback

                resolved, _ = resolve_file_with_data_fallback("/data/netdisk_rapid/runtime.db", fallback_name="netdisk_rapid/runtime.db")
                source_root = resolved.parent / "spool"
        spool = SpoolStore(
            source_root,
            max_bytes=_safe_int(getattr(self.settings, "NETDISK_RAPID_SPOOL_MAX_BYTES", 100 * 1024**3), default=100 * 1024**3),
            min_free_bytes=_safe_int(getattr(self.settings, "NETDISK_RAPID_SPOOL_MIN_FREE_BYTES", 1024**3), default=1024**3),
        )
        secrets = TaskSecretService(store=credentials)
        # Key setup is lazy until encrypted rows or a password are actually used.
        task_service = NetdiskRapidTaskService(
            store=store,
            global_options=RapidGlobalOptions(batch_max_concurrency=_safe_int(getattr(self.settings, "NETDISK_RAPID_BATCH_MAX_CONCURRENCY", 2), default=2)),
            route_resolver=_NativeRouteResolver(credentials),
            source_tree_registry=registry,
            detector=ShareProviderDetector(),
            task_secret_service=secrets,
            legacy_creation_guard=_retired_creation_guard,
        )
        task_service.native_only = True
        lister = RapidShareLister(detector=ShareProviderDetector(), provider_bridges={}, dynamic_manager=None, native_registry=registry)
        proof = ProofBuilder(store=store, resolver=ProofRangeResolver())
        target_factory = self._target_writer_factory or (lambda kind, credential, **kwargs: _build_target_writer(kind, credential, proof))
        executor = NativeRapidExecutor(
            store=store,
            source_registry=registry,
            credential_resolver=credentials,
            task_secret_service=secrets,
            target_writer_factory=target_factory,
            spool_store=spool,
            ordinary_upload_enabled=True,
        )
        runner = self._usecase or NetdiskRapidTaskRunner(
            store=store, ingest_executor=NativeOnlyRouteExecutor(native_executor=executor, task_secret_service=secrets)
        )
        worker = NetdiskRapidWorker(usecase=runner, store=store, max_concurrency=task_service.global_options.batch_max_concurrency)
        task_service.worker = worker
        task_service.native_executor = executor
        batch_worker = BatchExpansionWorker(
            coordinator=BatchTransferCoordinator(
                store=store, task_service=task_service, openlist_adapter=None, source_tree_registry=registry, task_secret_service=secrets
            )
        )
        task_service.batch_worker = batch_worker
        login = SourceLoginService(credentials, adapters=default_login_adapters())
        facade = NetdiskRapidFacade(task_service, capability_gateway=_NativeCapabilities(credentials, login), share_lister=lister, legacy_openlist_frozen=True)
        runtime = NetdiskRapidRuntime(store, worker, task_service, facade, batch_worker, credentials=credentials, source_registry=registry, login=login)
        _wire_realtime_push(store, self.settings)
        recovery_started_at = datetime.now(UTC)
        try:
            await worker.start()
            await batch_worker.start()
            await _resume_native_batches(store, batch_worker)
            runtime.recovery_task = asyncio.create_task(
                task_service.resume_pending_and_interrupted(started_at=recovery_started_at), name="netdisk-rapid-recovery"
            )
            runtime.recovery_task.add_done_callback(_report_recovery_failure)
            worker.track_recovery(runtime.recovery_task)
            cleanup = NativeTempResourceCleanupService(
                store=store,
                provider_registry=registry,
                credential_resolver=credentials,
                fallback_adapter=None,
                batch_size=_safe_int(getattr(self.settings, "NETDISK_RAPID_CLEANUP_BATCH_SIZE", 20), default=20),
            )
            runtime.cleanup_task = asyncio.create_task(
                _cleanup_loop(
                    cleanup,
                    interval_seconds=_safe_int(getattr(self.settings, "NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS", 300), default=300),
                    task_secrets=secrets,
                    store=store,
                ),
                name="netdisk-rapid-temp-cleanup",
            )
        except BaseException:
            await runtime.shutdown()
            raise
        self._runtime = runtime
        app.state.netdisk_rapid = runtime
        return runtime

    async def shutdown(self, app: FastAPI) -> None:
        runtime = self._runtime
        if runtime is not None:
            await runtime.shutdown()
            self._runtime = None
            app.state.netdisk_rapid = None


def _report_recovery_failure(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger = _get_factory_logger()
        if logger is not None:
            logger.fail(
                "Rapid 任务恢复中断：尚未排队的任务保留在存储中。请检查数据库和恢复错误后重新启动。",
                key="netdisk_rapid.recovery.failed",
                error_type=type(error).__name__,
            )


async def _resume_native_batches(store, batch_worker) -> None:
    cursor = None
    seen_cursors = set()
    while True:
        batches, next_cursor = await store.list_batches(limit=500, cursor=cursor, status=None)
        for batch in batches:
            if (
                batch.source_type == "provider_share_directory"
                and batch.target_type == "115_normal"
                and str(getattr(batch.route_mode, "value", batch.route_mode)) == "native_only"
                and batch.status.value in {"pending", "running"}
            ):
                await batch_worker.enqueue_batch(batch.batch_id)
        if not next_cursor:
            return
        if next_cursor in seen_cursors:
            raise RuntimeError("batch recovery pagination did not advance")
        seen_cursors.add(next_cursor)
        cursor = next_cursor


def _build_source_registry(http_client, credentials, store, settings):
    from services.netdisk_rapid.native.providers.aliyun import AliyunNativeSourceProvider
    from services.netdisk_rapid.native.providers.baidu import BaiduNativeSourceProvider
    from services.netdisk_rapid.native.providers.cloud189 import Cloud189NativeSourceProvider
    from services.netdisk_rapid.native.providers.guangya import GuangyaNativeSourceProvider
    from services.netdisk_rapid.native.providers.pan123 import Pan123NativeSourceProvider
    from services.netdisk_rapid.native.providers.pikpak import PikPakNativeSourceProvider
    from services.netdisk_rapid.native.providers.quark_uc import QuarkNativeSourceProvider, UcNativeSourceProvider
    from services.netdisk_rapid.native.providers.thunder import ThunderNativeSourceProvider

    providers = []
    managed = {"aliyun", "baidu", "cloud189", "quark", "uc", "thunder", "guangya"}
    for constructor in (
        AliyunNativeSourceProvider,
        BaiduNativeSourceProvider,
        QuarkNativeSourceProvider,
        UcNativeSourceProvider,
        Pan123NativeSourceProvider,
        PikPakNativeSourceProvider,
        Cloud189NativeSourceProvider,
        ThunderNativeSourceProvider,
        GuangyaNativeSourceProvider,
    ):
        kwargs = {"http_client": http_client, "credential_resolver": credentials}
        if constructor.provider_id in managed:
            kwargs.update(store=store, temp_resource_ttl_seconds=_safe_int(getattr(settings, "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS", 3600), default=3600))
        providers.append(constructor(**kwargs))
        if constructor.provider_id in {"quark", "uc"}:
            providers[-1].direct_download_first = True
    return NativeProviderRegistry(tuple(providers))


def _build_target_writer(kind, credential, proof):
    if kind != "115_normal":
        raise NetdiskRapidError("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target")
    cookie = str(credential.values.get("cookie") or "") if credential is not None else ""
    if not cookie:
        raise NetdiskRapidError("TARGET_AUTH_MISSING", "115 Cookie is not configured")
    sdk = _build_pan115_sdk_client(cookie)
    return Pan115UploadWriter(
        rapid_strategy=Pan115NormalRapidStrategy(cookie=cookie, sdk_client=sdk, proof_builder=proof),
        sdk_client=sdk,
        metadata_loader=lambda file_id: _load_pan115_metadata(sdk, file_id),
    )


async def _load_pan115_metadata(sdk_client, file_id):
    payload = await maybe_await(sdk_client.fs_file(file_id, async_=True))
    if not isinstance(payload, dict) or payload.get("state") is not True:
        raise NetdiskRapidError("TARGET_UPLOAD_VERIFY_FAILED", "115 target metadata response failed")
    rows = payload.get("data")
    row = rows[0] if isinstance(rows, list) and rows else rows
    if not isinstance(row, dict):
        raise NetdiskRapidError("TARGET_UPLOAD_VERIFY_FAILED", "115 target metadata is unavailable")
    return {
        "file_id": row.get("file_id") or row.get("fid") or row.get("id"),
        "name": row.get("file_name") or row.get("n") or row.get("name"),
        "size": row.get("file_size") if "file_size" in row else row.get("s", row.get("size")),
        "sha1": row.get("sha1") or row.get("sha"),
        "parent_id": row.get("parent_id") or row.get("cid") or row.get("pid"),
    }


async def _cleanup_loop(cleanup_service, *, interval_seconds, task_secrets=None, store=None):
    while True:
        cleanup_once = asyncio.create_task(_cleanup_once(cleanup_service, task_secrets, store), name="netdisk-rapid-temp-cleanup-once")
        try:
            await asyncio.shield(cleanup_once)
        except asyncio.CancelledError:
            await cleanup_once
            raise
        await asyncio.sleep(max(1, interval_seconds))


async def _cleanup_once(cleanup_service, task_secrets, store):
    now = datetime.now(UTC)
    await cleanup_service.run_once(now)
    if task_secrets is None or store is None:
        return

    async def owner_state(owner_type, owner_id, provider_id):
        from services.netdisk_rapid.provider_registry import connection_provider_id

        record = await (store.get_task(owner_id) if owner_type == "task" else store.get_batch(owner_id))
        if record is None:
            return None
        if connection_provider_id(record.provider) != provider_id:
            return "unknown"
        return record.status

    await task_secrets.cleanup_report(before=now, limit=cleanup_service.batch_size, owner_state=owner_state)


def _wire_realtime_push(store: Any, settings: Any) -> None:
    """为 store 注入 WebSocket 实时推送回调（任务状态变更 → 广播到 rapid.tasks 频道）。

    设计：
    - 回调只在 ``WEBSOCKET_ENABLED`` 开启时挂载；关闭则保持 None（零开销）。
    - 回调内部全程 try/except 兜底：实时推送是增强能力，绝不能拖垮任务主流程。
    - payload 用 ``task_view`` 构造（已剔除密码字段）+ ``jsonable_encoder`` 序列化，
      与 REST 响应同构，前端可直接 patch 本地任务列表。
    - emit 前用 ``event_bus.is_active`` 短路：分发服务未启动时跳过昂贵的序列化。
    """
    try:
        if not parse_bool_flag(getattr(settings, "WEBSOCKET_ENABLED", True), default=True):
            return
    except Exception:
        return

    from fastapi.encoders import jsonable_encoder

    from core.websocket import emit, get_event_bus
    from core.websocket.channels import RAPID_TASKS
    from services.netdisk_rapid.task_service import task_view

    bus = get_event_bus()

    def _on_task_change(record: Any, event_type: str) -> None:
        if not bus.is_active:
            return
        try:
            payload = jsonable_encoder(task_view(record))
            emit(RAPID_TASKS, event_type, {"task": payload})
        except Exception:
            _log = _get_factory_logger()
            if _log is not None:
                _log.warn_once(
                    "⚠️ 非关键异常已忽略：秒传任务实时推送失败（已抑制，不影响任务执行）。"
                    "建议：查看 traceback 确认序列化/事件总线状态；必要时设置 BIZ_DETAIL=1 输出细节。",
                    key="netdisk_rapid.realtime_push.failed",
                    exc_info=True,
                )

    store.on_task_change = _on_task_change


def _get_factory_logger():
    try:
        from core.logging import get_biz_logger_adapter

        return get_biz_logger_adapter(__name__)
    except Exception:
        return None


def _safe_int(value: object, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def _settings_text(value: object) -> str:
    if isinstance(value, bool):
        return ""
    return str(value or "").strip()


def _build_pan115_sdk_client(cookie: str) -> object:
    if not cookie:
        raise ValueError("115 cookie is required for a custom target directory")
    from integrations.cloud115.client import _create_p115_sdk
    from services.netdisk_rapid.targets.pan115_sdk_response import bind_upload_response_parser

    return bind_upload_response_parser(_create_p115_sdk(cookie))
