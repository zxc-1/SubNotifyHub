# -*- coding: utf-8 -*-
"""Dedup 公开 bootstrap seam。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from core.logging import get_biz_logger_adapter
from ports.media_workflows.catalog import ArtifactCatalogPort

from .client_registry import ClientRegistry
from .config_provider import DedupConfigProvider
from .config_provider import get_config_provider as _get_default_config_provider

logger = get_biz_logger_adapter(__name__)

_CLIENT_REGISTRY: Optional[ClientRegistry] = None


@dataclass(frozen=True, slots=True)
class CleanRuntime:
    """所有 provenance-aware clean 组件的同一运行时快照。"""

    plan_service: Any
    executor: Any
    index: Any
    catalog: Any
    plan_store: Any
    quarantine: Any
    resolver: Any
    db_path: str
    account_identity: str
    strm_roots: tuple[str, ...]
    quarantine_root: str


def get_client_registry() -> ClientRegistry:
    """返回 Dedup 客户端注册表。"""
    global _CLIENT_REGISTRY
    if _CLIENT_REGISTRY is None:
        _CLIENT_REGISTRY = ClientRegistry(config_provider=_get_default_config_provider())
    return _CLIENT_REGISTRY


def get_config_provider() -> DedupConfigProvider:
    """返回当前注册表正在使用的配置提供器。"""
    return get_client_registry()._config_provider


def get_cloud115_client(force_new: bool = False):
    return get_client_registry().cloud115_client(force_new=force_new)


def get_cloud115_file_ops(force_new: bool = False):
    return get_client_registry().cloud115_file_ops(force_new=force_new)


def get_emby_ops(force_new: bool = False):
    return get_client_registry().emby_ops(force_new=force_new)


def get_cloud115_gateway(force_new: bool = False):
    client = get_cloud115_client(force_new=force_new)
    if client is None:
        return None
    from .cloud115_gateway import Cloud115Gateway

    return Cloud115Gateway(client)


def get_emby_gateway(force_new: bool = False):
    return get_emby_ops(force_new=force_new)


_CLEAN_RUNTIME: CleanRuntime | None = None
_ARTIFACT_CATALOG: ArtifactCatalogPort | None = None


def set_artifact_catalog(catalog: ArtifactCatalogPort | None) -> None:
    global _ARTIFACT_CATALOG
    _ARTIFACT_CATALOG = catalog


def get_artifact_catalog() -> ArtifactCatalogPort | None:
    return _ARTIFACT_CATALOG


def init_clean_runtime(
    db_path: str | Path | None = None,
    *,
    force: bool = False,
    strm_roots: Sequence[str | Path] | None = None,
    quarantine_root: str | Path | None = None,
    account_identity: str | None = None,
    index: Any | None = None,
    catalog: Any | None = None,
    remote: Any | None = None,
) -> CleanRuntime:
    """装配清理计划、执行器和 provenance 依赖。

    所有 store 必须指向同一 SQLite 文件；这样扫描 finalize 写入的索引、
    STRM catalog 与 clean plan 不会因各自默认路径不同而互相看不到。
    """

    global _CLEAN_RUNTIME
    requested_db = str(Path(db_path)) if db_path is not None else str(Path(_default_db_path_for_runtime()))
    identity = str(_default_account_identity() if account_identity is None else account_identity).strip()
    roots = tuple(Path(item) for item in (strm_roots or _default_strm_roots()))
    resolved_quarantine = _resolve_quarantine_root(quarantine_root)
    requested_roots = tuple(str(root) for root in roots)
    if (
        _CLEAN_RUNTIME is not None
        and not force
        and _CLEAN_RUNTIME.db_path == requested_db
        and _CLEAN_RUNTIME.account_identity == identity
        and _CLEAN_RUNTIME.strm_roots == requested_roots
        and _CLEAN_RUNTIME.quarantine_root == str(resolved_quarantine)
    ):
        # 测试或热重载可能暂时清空了模块 setter；把既有快照重新发布即可，
        # 不重复创建 SQLite/客户端对象。
        from .services.clean_executor import get_clean_executor, set_clean_executor
        from .services.clean_plan_service import get_clean_plan_service, set_clean_plan_service
        from .services.index_service import get_index_service, set_index_service

        if get_clean_plan_service() is not _CLEAN_RUNTIME.plan_service:
            set_clean_plan_service(_CLEAN_RUNTIME.plan_service)
        if get_clean_executor() is not _CLEAN_RUNTIME.executor:
            set_clean_executor(_CLEAN_RUNTIME.executor)
        if get_index_service() is not _CLEAN_RUNTIME.index:
            set_index_service(_CLEAN_RUNTIME.index)
        return _CLEAN_RUNTIME

    from .services.clean_executor import CleanExecutor, set_clean_executor
    from .services.clean_plan_service import CleanPlanService, set_clean_plan_service
    from .services.index_service import IndexService, set_index_service
    from .services.local_quarantine import LocalQuarantine
    from .services.provenance_resolver import ProvenanceResolver
    from .stores.clean_plan_store import CleanPlanStore
    from .stores.result_index_store import ResultIndexStore
    from .stores.strm_catalog_store import StrmCatalogStore

    resolved_db = Path(db_path) if db_path is not None else Path(requested_db)
    resolved_db.parent.mkdir(parents=True, exist_ok=True)

    plan_store = CleanPlanStore(resolved_db)
    result_index = ResultIndexStore(resolved_db)
    index_service = index or IndexService(result_store=result_index)
    catalog_store = catalog or StrmCatalogStore(resolved_db)
    resolver = ProvenanceResolver(catalog=catalog_store, account_identity=identity)
    quarantine = LocalQuarantine(allowed_roots=roots, quarantine_root=resolved_quarantine)
    remote_ops = get_cloud115_file_ops() if remote is None else remote
    plan_service = CleanPlanService(index=index_service, resolver=resolver, store=plan_store, quarantine=quarantine)
    executor = CleanExecutor(store=plan_store, remote=remote_ops, local=quarantine, index=index_service)
    runtime = CleanRuntime(
        plan_service=plan_service,
        executor=executor,
        index=index_service,
        catalog=catalog_store,
        plan_store=plan_store,
        quarantine=quarantine,
        resolver=resolver,
        db_path=str(resolved_db),
        account_identity=identity,
        strm_roots=requested_roots,
        quarantine_root=str(resolved_quarantine),
    )
    set_clean_plan_service(plan_service)
    set_clean_executor(executor)
    set_index_service(index_service)
    _CLEAN_RUNTIME = runtime
    logger.ok("✅ Dedup provenance 清理运行时已装配：plan、executor、index、STRM catalog 共用同一 SQLite。")
    return runtime


def get_clean_runtime() -> CleanRuntime | None:
    return _CLEAN_RUNTIME


def reset_clean_runtime() -> None:
    """清空 clean runtime（测试和配置热重载使用）。"""

    global _CLEAN_RUNTIME
    _CLEAN_RUNTIME = None
    from .services.clean_executor import set_clean_executor
    from .services.clean_plan_service import set_clean_plan_service
    from .services.index_service import set_index_service

    set_clean_plan_service(None)
    set_clean_executor(None)
    set_index_service(None)


def _default_strm_roots() -> tuple[Path, ...]:
    raw = os.getenv("DEDUP_STRM_ROOTS") or os.getenv("DEDUP_STRM_ROOT") or "/media"
    parts = [part.strip() for chunk in raw.split(os.pathsep) for part in chunk.split(",")]
    return tuple(Path(part) for part in parts if part)


def _default_db_path_for_runtime() -> str:
    from .stores.scan_store import _default_db_path

    return str(_default_db_path())


def _default_account_identity() -> str:
    provider = get_config_provider()
    getter = getattr(provider, "get_cloud115_account_identity", None)
    if callable(getter):
        try:
            return str(getter() or "").strip()
        except Exception:
            logger.warn(
                "⚠️ 读取 115 账号身份失败：ownership 将保持 unresolved，主流程继续；建议检查 Cloud115 配置来源。",
                exc_info=True,
            )
    return str(os.getenv("DEDUP_ACCOUNT_IDENTITY") or os.getenv("DEDUP_CLOUD115_ACCOUNT_IDENTITY") or os.getenv("CLOUD115_ACCOUNT_IDENTITY") or "").strip()


def _resolve_quarantine_root(value: str | Path | None) -> Path:
    configured = value if value is not None else os.getenv("DEDUP_QUARANTINE_ROOT")
    if configured is not None and str(configured).strip():
        root = Path(str(configured).strip()).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        return root

    from core.data_paths import resolve_file_with_data_fallback

    root, _ = resolve_file_with_data_fallback(
        "/data/dedup/quarantine",
        fallback_name="dedup/quarantine",
        is_dir=True,
    )
    root.mkdir(parents=True, exist_ok=True)
    return root


def create_cleaner_with_client():
    """创建带真实客户端的 Cleaner。"""
    from .services.cleaner import Cleaner
    from .stores.operation_log import get_operation_log_store

    cloud115_ops = get_cloud115_file_ops()
    if cloud115_ops:
        logger.ok("✅ 清理服务已启用真实 115 客户端：后续清理操作将执行真实移动/删除。无需操作。")
    else:
        logger.warn("⚠️ 清理服务未启用真实 115 客户端：非 dry-run 清理将失败关闭。建议配置 CLOUD115_COOKIE 以启用真实清理。")
    return Cleaner(cloud115_ops=cloud115_ops, operation_log_store=get_operation_log_store())


def reset_clients() -> CleanRuntime | None:
    """Reset clients and atomically publish a fresh clean credential snapshot."""

    previous_runtime = _CLEAN_RUNTIME
    reset_clean_runtime()
    try:
        from .services.scanner import reset_media_scanner

        reset_media_scanner()
    except Exception as exc:
        logger.warn(
            "⚠️ 媒体扫描器重置失败：旧 clean runtime 已撤下，扫描器需重启后刷新。",
            错误=type(exc).__name__,
            exc_info=True,
        )
    get_client_registry().reset()
    try:
        from .services.cleaner import reset_cleaner

        reset_cleaner()
    except Exception as exc:
        logger.warn(
            "⚠️ 清理服务实例重置失败：客户端缓存已清空，但 Cleaner 可能仍需重启后刷新。建议检查 Dedup 服务初始化链路。",
            错误=type(exc).__name__,
            exc_info=True,
        )
    try:
        from .services.batch_ops import reset_batch_ops_service

        reset_batch_ops_service()
    except Exception as exc:
        logger.warn(
            "⚠️ 批量清理服务实例重置失败：客户端缓存已清空，但 BatchOpsService 可能仍持有旧 Cleaner。建议检查 Dedup 服务初始化链路。",
            错误=type(exc).__name__,
            exc_info=True,
        )
    rebuilt_runtime = None
    if previous_runtime is not None:
        rebuilt_runtime = init_clean_runtime(
            db_path=previous_runtime.db_path,
            force=True,
            strm_roots=previous_runtime.strm_roots,
            quarantine_root=previous_runtime.quarantine_root,
        )
    logger.ok("✅ 客户端实例已重置：Cloud115/Emby 缓存、Dedup 清理运行时与扫描器已刷新。")
    return rebuilt_runtime
