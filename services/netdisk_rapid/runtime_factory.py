from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI

from core.bool_flags import parse_bool_flag
from core.http.clients import get_http_client
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.batch_coordinator import BatchExpansionWorker, BatchTransferCoordinator
from services.netdisk_rapid.dynamic_storage import DynamicOpenListStorageManager, TempResourceCleanupService
from services.netdisk_rapid.facade import NetdiskRapidFacade
from services.netdisk_rapid.factory import build_runtime_config
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import RangeReader, RapidShareEntry, RapidShareListing, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.native_probe import NativeProbeRegistry
from services.netdisk_rapid.native_probes.pan115_share import Pan115ShareNativeProbe
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilityGateway
from services.netdisk_rapid.openlist_client import OpenListHttpApiClient
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver
from services.netdisk_rapid.openlist_move_client import OpenListMoveClient
from services.netdisk_rapid.openlist_move_executor import OpenListMoveExecutor
from services.netdisk_rapid.openlist_move_target import OpenListMoveTargetResolver, Pan115CidPathGateway
from services.netdisk_rapid.openlist_stock_share import StockOpenListShareStorageGateway
from services.netdisk_rapid.openlist_storage_credentials import OpenListStorageCredentialGateway
from services.netdisk_rapid.options import RapidGlobalOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.quark_share_bridge import QuarkSavedShareCleanupAdapter, QuarkShareBridge
from services.netdisk_rapid.quark_share_client import QuarkShareClient
from services.netdisk_rapid.range_reader import HttpRangeReader
from services.netdisk_rapid.same_provider import Pan115ShareReceiveStrategy
from services.netdisk_rapid.share_lister import RapidShareLister
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy, Pan115NormalUploadStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy, Pan115OpenUploadStrategy
from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.upload_fallback import DisabledUploadFallback
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadFallbackUploader, UploadProgressSink
from services.netdisk_rapid.usecase import NetdiskRapidUsecase
from services.netdisk_rapid.worker import NetdiskRapidWorker


@dataclass
class NetdiskRapidRuntime:
    store: Any
    worker: NetdiskRapidWorker
    task_service: NetdiskRapidTaskService
    facade: NetdiskRapidFacade
    batch_worker: BatchExpansionWorker | None = None
    cleanup_task: asyncio.Task | None = None

    async def shutdown(self) -> None:
        if self.batch_worker is not None:
            await self.batch_worker.stop_accepting()
        if self.cleanup_task is not None:
            self.cleanup_task.cancel()
            await asyncio.gather(self.cleanup_task, return_exceptions=True)
        if self.batch_worker is not None:
            await self.batch_worker.drain_or_cancel()
        await self.worker.stop_accepting()
        await self.worker.drain_or_cancel()


@dataclass(frozen=True)
class _RuntimeComponents:
    runner: NetdiskRapidTaskRunner
    openlist_adapter: OpenListAdapter
    capability_gateway: OpenListCapabilityGateway
    cleanup_service: TempResourceCleanupService
    share_lister: Any


class _SharedHttpClientProxy:
    async def get(self, *args: Any, **kwargs: Any) -> Any:
        client = await get_http_client()
        return await maybe_await(client.get(*args, **kwargs))

    async def post(self, *args: Any, **kwargs: Any) -> Any:
        client = await get_http_client()
        return await maybe_await(client.post(*args, **kwargs))


class NetdiskRapidRuntimeFactory:
    def __init__(self, *, settings: Any, store: Any | None = None, usecase: Any | None = None) -> None:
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

        persistent_runtime = self._store is not None or _has_any_runtime_transport(self.settings, config)
        store = self._store or (PersistentNetdiskRapidStore() if persistent_runtime else AsyncInMemoryNetdiskRapidStore())
        _wire_realtime_push(store, self.settings)
        components = await self._build_runtime_components(store, config)
        runner = self._usecase or components.runner
        worker = NetdiskRapidWorker(usecase=runner)
        service = NetdiskRapidTaskService(
            store=store,
            worker=worker,
            global_options=RapidGlobalOptions(
                allow_hybrid_hash=config.allow_hybrid_hash,
                hybrid_max_bytes=config.hybrid_max_bytes,
                upload_fallback_enabled=config.upload_fallback_enabled,
                upload_fallback_max_bytes=config.upload_fallback_max_bytes,
                batch_max_concurrency=_safe_int(getattr(self.settings, "NETDISK_RAPID_BATCH_MAX_CONCURRENCY", 2), default=2),
                single_confirm_max_bytes=_safe_int(getattr(self.settings, "NETDISK_RAPID_SINGLE_CONFIRM_MAX_BYTES", 0), default=0),
                upload_fallback_confirm=parse_bool_flag(getattr(self.settings, "NETDISK_RAPID_UPLOAD_FALLBACK_CONFIRM", False), default=False),
            ),
        )
        batch_worker = BatchExpansionWorker(
            coordinator=BatchTransferCoordinator(store=store, task_service=service, openlist_adapter=components.openlist_adapter)
        )
        service.batch_worker = batch_worker
        cleanup_task = (
            asyncio.create_task(
                _cleanup_loop(
                    components.cleanup_service,
                    interval_seconds=_safe_int(getattr(self.settings, "NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS", 300), default=300),
                ),
                name="netdisk-rapid-temp-cleanup",
            )
            if persistent_runtime
            else None
        )
        runtime = NetdiskRapidRuntime(
            store=store,
            worker=worker,
            task_service=service,
            facade=NetdiskRapidFacade(service, capability_gateway=components.capability_gateway, share_lister=components.share_lister),
            batch_worker=batch_worker,
            cleanup_task=cleanup_task,
        )
        await worker.start()
        await batch_worker.start()
        if persistent_runtime:
            await service.resume_pending_and_interrupted()
        self._runtime = runtime
        app.state.netdisk_rapid = runtime
        return runtime

    async def _build_runtime_components(self, store: Any, config) -> _RuntimeComponents:
        http_client = _SharedHttpClientProxy()
        openlist_api = OpenListHttpApiClient(base_url=config.openlist_base_url or "", token=config.openlist_token or "", http_client=http_client)
        credential_gateway = OpenListStorageCredentialGateway(openlist_api, ttl_seconds=60)
        capability_gateway = OpenListCapabilityGateway(openlist_api, ttl_seconds=60, credential_gateway=credential_gateway)
        stock_share_gateway = StockOpenListShareStorageGateway(openlist_api, aliyun_credential_gateway=credential_gateway)
        openlist_adapter = OpenListAdapter(
            base_url=config.openlist_base_url or "",
            token=config.openlist_token or "",
            api_client=openlist_api,
            http_client=http_client,
            dynamic_storage_gateway=stock_share_gateway,
        )
        dynamic_manager = DynamicOpenListStorageManager(
            store=store,
            adapter=openlist_adapter,
            capability_gateway=capability_gateway,
            ttl_seconds=_safe_int(getattr(self.settings, "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS", 3600), default=3600),
        )
        temp_ttl_seconds = _safe_int(getattr(self.settings, "NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS", 3600), default=3600)
        quark_bridge = QuarkShareBridge(
            credential_gateway, QuarkShareClient(http_client), openlist_adapter, store=store, selection_lease_seconds=temp_ttl_seconds
        )
        uc_bridge = QuarkShareBridge(
            credential_gateway,
            QuarkShareClient(http_client, provider="uc"),
            openlist_adapter,
            store=store,
            provider_name="uc_share",
            credential_method="get_uc",
            identity_prefix="uc-share",
            display_name="UC",
            selection_lease_seconds=temp_ttl_seconds,
        )
        provider_bridges = {"quark_share": quark_bridge, "uc_share": uc_bridge}
        detector = ShareProviderDetector()
        fallback = OpenListFallbackResolver(
            adapter=openlist_adapter,
            dynamic_manager=dynamic_manager,
            provider_bridges=provider_bridges,
        )
        cleanup_service = TempResourceCleanupService(
            store=store,
            adapter=QuarkSavedShareCleanupAdapter(provider_bridges, openlist_adapter),
            batch_size=_safe_int(getattr(self.settings, "NETDISK_RAPID_CLEANUP_BATCH_SIZE", 20), default=20),
        )
        proof_builder = ProofBuilder(store=store, resolver=ProofRangeResolver())
        normal_cookie = _settings_text(getattr(self.settings, "CLOUD115_COOKIE", ""))
        normal_configured = bool(normal_cookie)
        normal_target = (
            Pan115NormalRapidStrategy(cookie=normal_cookie, http_client=http_client, proof_builder=proof_builder)
            if normal_configured
            else _DisabledRapidTarget("115_normal")
        )
        open_access_token = _settings_text(getattr(self.settings, "CLOUD115_OPEN_ACCESS_TOKEN", ""))
        open_refresh_token = _settings_text(getattr(self.settings, "CLOUD115_OPEN_REFRESH_TOKEN", ""))
        open_token_provider = _StaticOpenTokenProvider(open_access_token, open_refresh_token or None)
        open_configured = bool(open_access_token)
        open_target = (
            Pan115OpenRapidStrategy(http_client=http_client, proof_builder=proof_builder, token_provider=open_token_provider)
            if open_configured
            else _DisabledRapidTarget("115_open")
        )
        targets = {"115_normal": normal_target, "115_open": open_target}
        upload_targets: dict[str, Any] = {}
        if normal_configured:
            upload_targets["115_normal"] = Pan115NormalUploadStrategy(cookie=normal_cookie)
        if open_configured:
            upload_targets["115_open"] = Pan115OpenUploadStrategy(token_provider=open_token_provider, http_client=http_client)
        uploader = _RuntimeUploadFallback(upload_targets) if config.upload_fallback_enabled else DisabledUploadFallback()
        pan115_inspect_client = _RuntimePan115ShareInspectClient(cookie=normal_cookie)
        native_probes = {
            "115_share": Pan115ShareNativeProbe(
                client=pan115_inspect_client,
                reader_factory=lambda url, headers: HttpRangeReader(url, headers, client=http_client),
            )
        }
        share_lister = RapidShareLister(
            detector=detector,
            native_listers={"115_share": pan115_inspect_client},
            provider_bridges=provider_bridges,
            dynamic_manager=dynamic_manager,
        )
        # The legacy usecase owns a synchronous internal audit store. Runtime
        # task persistence remains on the async store used by the runner.
        usecase = NetdiskRapidUsecase(
            detector,
            NativeProbeRegistry(native_probes),
            Pan115ShareReceiveStrategy(cookie=normal_cookie, http_client=http_client if normal_configured else None),
            fallback,
            openlist_adapter,
            RapidMaterialResolver(allow_hybrid_hash=config.allow_hybrid_hash, hybrid_max_bytes=config.hybrid_max_bytes),
            targets,
            uploader=uploader,
        )
        move_client = OpenListMoveClient(
            base_url=config.openlist_base_url or "",
            token=config.openlist_token or "",
            http_client=http_client,
        )
        move_target_resolver = OpenListMoveTargetResolver(
            openlist_api=openlist_api,
            cid_gateway=Pan115CidPathGateway(sdk_client_factory=lambda: _build_pan115_sdk_client(normal_cookie)),
        )
        move_executor = OpenListMoveExecutor(
            store=store,
            detector=detector,
            provider_bridges=provider_bridges,
            openlist_adapter=openlist_adapter,
            openlist_api=openlist_api,
            target_resolver=move_target_resolver,
            move_client=move_client,
        )
        return _RuntimeComponents(
            runner=NetdiskRapidTaskRunner(
                store=store,
                usecase=usecase,
                target_configured={"115_normal": normal_configured, "115_open": open_configured},
                move_executor=move_executor,
            ),
            openlist_adapter=openlist_adapter,
            capability_gateway=capability_gateway,
            cleanup_service=cleanup_service,
            share_lister=share_lister,
        )

    async def shutdown(self, app: FastAPI) -> None:
        runtime = self._runtime or getattr(app.state, "netdisk_rapid", None)
        if runtime is None:
            return
        await runtime.shutdown()
        self._runtime = None
        app.state.netdisk_rapid = None


def build_probe_capability_gateway(*, base_url: str, token: str) -> OpenListCapabilityGateway:
    """Build a one-shot capability gateway bound to the given base_url/token.

    Used by the "test connection before save" probe endpoint: it must exercise the
    values currently typed into the form, not the (possibly stale) runtime singleton.
    TTL is tiny so a fresh probe never returns a cached verdict from a prior call.
    """
    http_client = _SharedHttpClientProxy()
    openlist_api = OpenListHttpApiClient(base_url=base_url or "", token=token or "", http_client=http_client)
    credential_gateway = OpenListStorageCredentialGateway(openlist_api, ttl_seconds=1)
    return OpenListCapabilityGateway(openlist_api, ttl_seconds=1, credential_gateway=credential_gateway)


def _has_any_runtime_transport(settings: Any, config) -> bool:
    openlist_configured = bool(config.openlist_base_url and config.openlist_token)
    normal_configured = bool(_settings_text(getattr(settings, "CLOUD115_COOKIE", "")))
    open_configured = bool(_settings_text(getattr(settings, "CLOUD115_OPEN_ACCESS_TOKEN", "")))
    return openlist_configured or normal_configured or open_configured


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


class _DisabledRapidTarget:
    def __init__(self, target_type: str) -> None:
        self.target_type = target_type

    async def rapid_upload(self, request: RapidUploadRequest, range_reader: RangeReader | None) -> RapidUploadResult:
        return RapidUploadResult(
            False,
            None,
            None,
            False,
            "TARGET_TRANSPORT_NOT_CONFIGURED",
            f"target transport is not configured: {self.target_type}",
        )


class _StaticOpenTokenProvider:
    def __init__(self, access_token: str, refresh_token: str | None) -> None:
        self._access_token = access_token
        self._refresh_token = refresh_token

    async def get_access_token(self) -> str:
        return self._access_token

    async def refresh_access_token(self) -> str:
        return self._access_token


class _RuntimeUploadFallback:
    def __init__(self, target_strategies: dict[str, Any]) -> None:
        self._target_strategies = dict(target_strategies)
        self._uploader = UploadFallbackUploader()

    async def upload(
        self,
        source_identity: str,
        reader: RangeReader | None,
        target_cid: str,
        *,
        file_name: str | None = None,
        file_size: int | None = None,
        file_sha1: str | None = None,
        target_type: str | None = None,
        progress_sink: UploadProgressSink | None = None,
    ) -> RapidUploadResult:
        if not file_name or file_size is None:
            return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_METADATA_MISSING", "upload fallback metadata is missing")
        strategy = self._target_strategies.get(str(target_type or ""))
        if strategy is None:
            return RapidUploadResult(False, None, None, False, "TARGET_TRANSPORT_NOT_CONFIGURED", f"target upload is not configured: {target_type}")
        request = UploadFallbackRequest(
            source_identity=source_identity,
            file_name=file_name,
            file_size=file_size,
            target_cid=target_cid,
            file_sha1=file_sha1,
        )
        return await self._uploader.upload(request, reader, strategy, progress_sink=progress_sink)


class _RuntimePan115ShareInspectClient:
    def __init__(self, *, cookie: str) -> None:
        self.cookie = cookie

    async def list_share_entries(self, share_id: str, receive_code: str | None, *, cid: str = "0") -> RapidShareListing:
        """列出 115 分享内某一层（cid）的全部目录项（不递归），供 TG 选择清单/钻入。"""
        from integrations.share115 import Share115Client
        from integrations.share115.share115_resolve_helpers import snap_paged_files

        try:
            level_cid = int(str(cid or "0").strip() or "0")
        except (TypeError, ValueError):
            level_cid = 0
        async with Share115Client(cookie=self.cookie) as client:
            _payload0, files_all, _paging = await snap_paged_files(
                client,
                share_code=share_id,
                receive_code=receive_code,
                cid=level_cid,
            )
        ordered = sorted(files_all, key=lambda item: (item.name.casefold(), str(item.file_id)))
        entries = tuple(RapidShareEntry(name=item.name, size=int(item.size), is_dir=bool(item.is_dir), ref=str(item.file_id)) for item in ordered)
        return RapidShareListing(entries=entries, total=len(entries))

    async def inspect_first_file(self, share_id: str, receive_code: str | None) -> dict[str, object]:
        from integrations.share115 import Share115Client
        from integrations.share115.share115_extract import extract_share_files

        async with Share115Client(cookie=self.cookie) as client:
            payload = await client.snap(share_code=share_id, receive_code=receive_code, cid=0, offset=0, limit=1)
        files = extract_share_files(payload)
        first = next((item for item in files if not item.is_dir), files[0] if files else None)
        if first is None:
            raise RuntimeError("115 share has no selectable file")
        raw = _first_raw_file(payload)
        return {
            "share_code": share_id,
            "receive_code": receive_code,
            "file_id": first.file_id,
            "name": first.name,
            "size": first.size,
            "sha1": _pick_raw(raw, "sha1", "sha", "sha"),
            "download_url": _pick_raw(raw, "download_url", "url", "dlink"),
            "headers": {},
        }


def _first_raw_file(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    root = data if isinstance(data, dict) else payload
    items = root.get("list") or root.get("filelist") or root.get("files") or root.get("items") or []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                return item
    return {}


def _pick_raw(payload: dict[str, Any], *names: str) -> str:
    for name in names:
        value = payload.get(name)
        text = str(value or "").strip()
        if text:
            return text
    return ""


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

    return _create_p115_sdk(cookie)


async def _cleanup_loop(cleanup_service: TempResourceCleanupService, *, interval_seconds: int) -> None:
    interval = max(60, int(interval_seconds or 300))
    while True:
        cleanup_once = asyncio.create_task(cleanup_service.run_once(datetime.now(UTC)), name="netdisk-rapid-temp-cleanup-once")
        try:
            await asyncio.shield(cleanup_once)
        except asyncio.CancelledError:
            await cleanup_once
            raise
        await asyncio.sleep(interval)
