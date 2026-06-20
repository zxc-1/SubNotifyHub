"""清理服务

实现媒体文件清理功能，支持移动、回收站、删除三种方式。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Tuple

from core.logging import get_biz_logger_adapter
from services.dedup.services.errors import OperationLogPersistenceError

from ..models import (
    CleanFileDetail,
    CleanRequest,
    CleanResult,
    DuplicateGroup,
    MediaFile,
    OperationFile,
)

if TYPE_CHECKING:
    from .whitelist import WhitelistManager

logger = get_biz_logger_adapter(__name__)


def _bootstrap_module():
    return import_module("services.dedup.bootstrap")


class Cleaner:
    """清理服务

    支持三种清理方式：
    - move: 移动到指定目录
    - trash: 移动到回收站
    - delete: 永久删除

    特性：
    - 容错处理：单个文件失败不影响其他文件
    - 支持 dry_run 模式预览清理结果
    - 支持导出重复文件列表为 JSON
    - 支持白名单保护
    """

    def __init__(
        self,
        cloud115_ops: Optional[Any] = None,
        whitelist_manager: Optional["WhitelistManager"] = None,
        operation_log_store: Optional[Any] = None,
    ) -> None:
        """初始化清理服务

        Args:
            cloud115_ops: 115 网盘文件操作客户端（可选，用于实际执行清理）
            whitelist_manager: 白名单管理器（可选，用于检查文件保护状态）
            operation_log_store: 操作日志存储（可选，用于记录真实清理变更）
        """
        self._cloud115_ops = cloud115_ops
        self._whitelist_manager = whitelist_manager
        self._operation_log_store = operation_log_store
        self._file_cache: Dict[str, MediaFile] = {}
        self._group_cache: Dict[str, DuplicateGroup] = {}
        self._cache_source: Optional[str] = None

    def set_whitelist_manager(self, manager: "WhitelistManager") -> None:
        """设置白名单管理器

        Args:
            manager: 白名单管理器
        """
        self._whitelist_manager = manager

    def set_file_cache(self, files: List[MediaFile], *, source: str = "manual") -> None:
        """设置文件缓存，用于获取文件大小等信息

        Args:
            files: 媒体文件列表
        """
        self._file_cache = {f.file_id: f for f in files}
        self._group_cache = {}
        self._cache_source = source

    def set_group_cache(self, groups: List[DuplicateGroup], *, source: str = "manual") -> None:
        """设置重复组缓存，用于追踪受影响的组

        Args:
            groups: 重复组列表
        """
        self._group_cache = {g.group_id: g for g in groups}
        self._file_cache = {}
        # 同时重建文件缓存，避免旧扫描结果中的文件跨请求残留。
        for group in groups:
            for f in group.files:
                self._file_cache[f.file_id] = f
        self._cache_source = source

    def _clear_task_cache(self) -> None:
        self._group_cache.clear()
        self._file_cache.clear()
        self._cache_source = None

    async def _hydrate_cache_from_task(self, task_id: Optional[str]) -> None:
        """根据 task_id 从 TaskStore 水合文件/组缓存。

        与 FileOpsService._find_file 行为对齐：
        - task_id 非空时拉取该任务的扫描结果；
        - task_id 为 None 时回退到最近一次完成的扫描任务；
        - 缺失/空结果时清空既有缓存，避免复用上一请求的陈旧扫描结果。

        这是 /clean/* 端点修复空缓存绕过白名单漏洞的核心入口；
        调用方必须先调用本方法再进入清理主流程。

        Args:
            task_id: 任务 ID，可选
        """
        try:
            from ..stores.task_store import get_task_store

            store = get_task_store()
            groups = None
            if task_id:
                groups = await store.get_results(task_id)
            else:
                latest = await store.get_latest_completed_task()
                if latest:
                    groups = await store.get_results(latest.task_id)
            if groups:
                self.set_group_cache(groups, source="task")
            elif task_id or self._cache_source == "task":
                self._clear_task_cache()
        except Exception as exc:
            if task_id or self._cache_source == "task":
                self._clear_task_cache()
            logger.warn(
                "⚠️ 清理缓存水合失败：无法从 TaskStore 读取扫描结果，已清除 task 来源缓存以避免复用陈旧扫描结果。建议检查 TaskStore 可用性。",
                错误=type(exc).__name__,
                task_id=str(task_id) if task_id else "",
                exc_info=True,
            )

    async def clean_files(
        self,
        request: CleanRequest,
        file_cache: Optional[Dict[str, MediaFile]] = None,
    ) -> CleanResult:
        """执行清理操作

        Args:
            request: 清理请求
            file_cache: 文件缓存（可选，用于获取文件大小）

        Returns:
            清理结果
        """
        # 先从任务 store 水合缓存（task_id 非空时使用特定任务，否则回退到最近完成任务）；
        # 这是 /clean/* 端点修复空缓存绕过白名单漏洞的关键步骤。
        await self._hydrate_cache_from_task(request.task_id)
        if file_cache:
            self._file_cache.update(file_cache)

        # dry_run 模式：只预览不执行
        if request.dry_run:
            return await self._preview_clean(request)

        result = CleanResult()
        affected_groups: Set[str] = set()

        # 先检查白名单
        protected_file_ids: Set[str] = set()
        if self._whitelist_manager is not None:
            for file_id in request.file_ids:
                file_info = self._file_cache.get(file_id)
                if file_info:
                    is_protected = await self._whitelist_manager.is_path_protected(file_info.path)
                    if is_protected:
                        protected_file_ids.add(file_id)

        for file_id in request.file_ids:
            # 获取文件信息
            file_info = self._file_cache.get(file_id)
            file_size = file_info.size if file_info else 0

            # 检查白名单
            if file_id in protected_file_ids:
                result.skipped_count += 1
                result.file_details.append(
                    CleanFileDetail(
                        file_id=file_id,
                        path=file_info.path if file_info else "",
                        name=file_info.name if file_info else "",
                        size=file_size,
                        status="skipped",
                        reason="白名单保护",
                    )
                )
                continue

            try:
                # 执行清理
                success = await self._execute_clean(
                    file_id=file_id,
                    action=request.action,
                    target_dir=request.target_dir,
                )

                if success:
                    result.success_count += 1
                    result.released_size += file_size
                    result.file_details.append(
                        CleanFileDetail(
                            file_id=file_id,
                            path=file_info.path if file_info else "",
                            name=file_info.name if file_info else "",
                            size=file_size,
                            status="success",
                        )
                    )
                    # 追踪受影响的组
                    self._track_affected_group(file_id, affected_groups)
                else:
                    result.failed_count += 1
                    result.failed_files.append(
                        {
                            "file_id": file_id,
                            "error": "清理操作失败",
                        }
                    )
                    result.file_details.append(
                        CleanFileDetail(
                            file_id=file_id,
                            path=file_info.path if file_info else "",
                            name=file_info.name if file_info else "",
                            size=file_size,
                            status="failed",
                            reason="清理操作失败",
                        )
                    )

            except Exception as e:
                logger.fail(
                    "❌ 清理文件失败：执行文件清理时发生异常。建议检查文件状态与 115 客户端/网络。", 文件ID=file_id, 错误=type(e).__name__, exc_info=True
                )
                result.failed_count += 1
                result.failed_files.append(
                    {
                        "file_id": file_id,
                        "error": str(e),
                    }
                )
                result.file_details.append(
                    CleanFileDetail(
                        file_id=file_id,
                        path=file_info.path if file_info else "",
                        name=file_info.name if file_info else "",
                        size=file_size,
                        status="failed",
                        reason=str(e),
                    )
                )

        result.affected_groups = list(affected_groups)
        await self._log_clean_operation(request, result)
        return result

    async def _log_clean_operation(self, request: CleanRequest, result: CleanResult) -> None:
        """记录真实清理操作。

        OperationLogStore 同时承担 undo 账本，因此只记录实际成功变更的文件；
        failed/skipped 文件不能进入 files payload，避免后续撤销时误恢复未变更文件。
        """
        if request.dry_run or self._operation_log_store is None or result.success_count <= 0:
            return

        files = [
            OperationFile(
                file_id=detail.file_id,
                path=detail.path,
                name=detail.name,
                size=detail.size,
                original_path=detail.path,
                target_path=request.target_dir or "" if request.action == "move" else "",
            )
            for detail in result.file_details
            if detail.status == "success"
        ]
        if not files:
            return

        is_partial = result.failed_count > 0 or result.skipped_count > 0
        error_message = ""
        if is_partial:
            error_message = f"failed={result.failed_count} skipped={result.skipped_count}"

        try:
            await self._operation_log_store.log_operation(
                op_type=request.action,
                files=files,
                status="partial" if is_partial else "success",
                error_message=error_message,
            )
        except Exception as exc:
            logger.fail(
                "❌ 操作日志写入失败：清理操作已完成但撤销账本未保存。建议暂停继续清理并检查 operation log 存储。",
                操作=str(request.action),
                成功文件数=len(files),
                错误=type(exc).__name__,
                exc_info=True,
            )
            raise OperationLogPersistenceError("operation log was not persisted") from exc

    def _track_affected_group(self, file_id: str, affected_groups: Set[str]) -> None:
        """追踪受影响的重复组

        Args:
            file_id: 文件 ID
            affected_groups: 受影响的组 ID 集合
        """
        for group_id, group in self._group_cache.items():
            for f in group.files:
                if f.file_id == file_id:
                    affected_groups.add(group_id)
                    return

    async def preview_clean(
        self,
        request: CleanRequest,
        file_cache: Optional[Dict[str, MediaFile]] = None,
    ) -> CleanResult:
        """公开清理预览契约，供 API 与批处理路径复用。"""
        await self._hydrate_cache_from_task(request.task_id)
        if file_cache:
            self._file_cache.update(file_cache)
        return await self._preview_clean(request)

    async def _preview_clean(self, request: CleanRequest) -> CleanResult:
        """预览清理结果（dry_run 模式）

        生成详细的清理预览报告，包含：
        - 将删除的文件列表
        - 将释放的空间
        - 受影响的重复组
        - 白名单文件标记为"跳过"

        Args:
            request: 清理请求

        Returns:
            预览结果
        """
        result = CleanResult(is_dry_run=True)
        affected_groups: Set[str] = set()

        # 先检查白名单
        protected_file_ids: Set[str] = set()
        if self._whitelist_manager is not None:
            for file_id in request.file_ids:
                file_info = self._file_cache.get(file_id)
                if file_info:
                    is_protected = await self._whitelist_manager.is_path_protected(file_info.path)
                    if is_protected:
                        protected_file_ids.add(file_id)

        for file_id in request.file_ids:
            file_info = self._file_cache.get(file_id)

            if file_info:
                # 检查白名单
                if file_id in protected_file_ids:
                    result.skipped_count += 1
                    result.file_details.append(
                        CleanFileDetail(
                            file_id=file_id,
                            path=file_info.path,
                            name=file_info.name,
                            size=file_info.size,
                            status="skipped",
                            reason="白名单保护",
                        )
                    )
                else:
                    result.success_count += 1
                    result.released_size += file_info.size
                    result.file_details.append(
                        CleanFileDetail(
                            file_id=file_id,
                            path=file_info.path,
                            name=file_info.name,
                            size=file_info.size,
                            status="pending",
                        )
                    )
                    # 追踪受影响的组
                    self._track_affected_group(file_id, affected_groups)
            else:
                # 文件不在缓存中，标记为跳过
                result.skipped_count += 1
                result.file_details.append(
                    CleanFileDetail(
                        file_id=file_id,
                        path="",
                        name="",
                        size=0,
                        status="skipped",
                        reason="文件信息不存在",
                    )
                )

        result.affected_groups = list(affected_groups)
        return result

    async def _execute_clean(
        self,
        file_id: str,
        action: str,
        target_dir: Optional[str] = None,
    ) -> bool:
        """执行单个文件的清理操作

        Args:
            file_id: 文件 ID
            action: 清理方式 (move/trash/delete)
            target_dir: 移动目标目录 ID（仅 move 时使用，字符串格式的目录 ID）

        Returns:
            是否成功
        """
        if self._cloud115_ops is None:
            logger.warn(
                "⚠️ 清理操作已拒绝：缺少 115 文件操作客户端，非 dry-run 不允许模拟成功。建议配置 CLOUD115_COOKIE 后重试。",
                文件ID=file_id,
                操作=str(action),
            )
            return False

        try:
            if action == "move":
                if not target_dir:
                    logger.warn("⚠️ 清理操作已拒绝：移动操作缺少目标目录 target_dir。建议在 UI 中选择目标目录后重试。", 文件ID=file_id)
                    return False
                # target_dir 是目录 ID（字符串格式），转换为整数
                try:
                    target_cid = int(target_dir)
                except ValueError:
                    logger.warn("⚠️ 清理操作已拒绝：目标目录 ID 格式无效（必须为整数 cid）。建议重新选择目录后重试。", 文件ID=file_id, 目标=str(target_dir))
                    return False
                return await self._cloud115_ops.move_file(file_id, target_cid)

            elif action == "trash":
                return await self._cloud115_ops.delete_file(file_id, to_recycle=True)

            elif action == "delete":
                return await self._cloud115_ops.delete_file(file_id, to_recycle=False)

            else:
                logger.warn("⚠️ 清理操作已拒绝：未知的清理方式。建议使用 move/trash/delete 之一。", 操作=str(action))
                return False

        except Exception as e:
            logger.fail(
                "❌ 执行清理操作失败：清理过程中发生异常，已返回失败结果。建议查看错误堆栈并检查 115 客户端状态。",
                文件ID=file_id,
                操作=str(action),
                错误=type(e).__name__,
                exc_info=True,
            )
            return False

    def export_duplicates(
        self,
        groups: List[DuplicateGroup],
        include_recommended: bool = False,
    ) -> str:
        """导出重复文件列表为 JSON

        Args:
            groups: 重复组列表
            include_recommended: 是否包含推荐保留的文件

        Returns:
            JSON 字符串
        """
        export_data = {
            "export_time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "total_groups": len(groups),
            "total_files": 0,
            "total_reclaimable_size": 0,
            "groups": [],
        }

        for group in groups:
            group_data = {
                "group_id": group.group_id,
                "media_title": group.media_title,
                "media_id": group.media_id,
                "media_type": group.media_type,
                "match_type": group.match_type,
                "is_exact_duplicate": group.is_exact_duplicate,
                "file_count": group.file_count,
                "total_size": group.total_size,
                "reclaimable_size": group.reclaimable_size,
                "recommended_file_id": group.recommended_file_id,
                "files": [],
            }

            for f in group.files:
                # 跳过推荐保留的文件（除非明确要求包含）
                if not include_recommended and f.is_recommended:
                    continue

                file_data = {
                    "file_id": f.file_id,
                    "path": f.path,
                    "name": f.name,
                    "size": f.size,
                    "sha1": f.sha1,
                    "resolution": f.resolution,
                    "codec": f.codec,
                    "source": f.source,
                    "quality_score": f.quality_score,
                    "is_recommended": f.is_recommended,
                    "is_adult": f.is_adult,
                }
                group_data["files"].append(file_data)
                export_data["total_files"] += 1

            export_data["total_reclaimable_size"] += group.reclaimable_size
            export_data["groups"].append(group_data)

        return json.dumps(export_data, ensure_ascii=False, indent=2)

    def get_clean_recommendation(
        self,
        group: DuplicateGroup,
    ) -> Tuple[List[str], str]:
        """获取清理建议

        对于 SHA1 完全重复（is_exact_duplicate=True），推荐删除所有副本只保留一个。
        对于版本重复，推荐保留评分最高的版本。

        Args:
            group: 重复组

        Returns:
            (建议清理的文件 ID 列表, 建议说明)
        """
        files_to_clean: List[str] = []

        for f in group.files:
            if not f.is_recommended:
                files_to_clean.append(f.file_id)

        if group.is_exact_duplicate:
            reason = f"SHA1 完全重复，建议删除 {len(files_to_clean)} 个副本"
        else:
            reason = f"版本重复，建议保留评分最高的版本（{group.recommended_file_id}）"

        return files_to_clean, reason


# 全局单例
_cleaner: Optional[Cleaner] = None


def get_cleaner() -> Cleaner:
    """获取全局清理服务实例

    自动注入真实的 115 客户端（如果已配置）
    """
    global _cleaner
    if _cleaner is None:
        try:
            _cleaner = _bootstrap_module().create_cleaner_with_client()
        except Exception as e:
            logger.warn(
                "⚠️ 清理服务已降级：创建带客户端的 Cleaner 失败，将使用默认实例；非 dry-run 清理会失败关闭。建议检查 CLOUD115_COOKIE 与依赖注入。",
                错误=type(e).__name__,
                exc_info=True,
            )
            _cleaner = Cleaner()
    if _cleaner is None:
        _cleaner = Cleaner()
    return _cleaner


def reset_cleaner() -> None:
    """重置清理服务实例（用于配置更新后刷新）"""
    global _cleaner
    _cleaner = None
