"""单文件操作服务

实现对单个文件的操作：
- 获取文件详情（含评分明细）
- 设置推荐版本
- 清理单个文件
- 获取缩略图 URL

Validates: Requirements 23.1, 23.2, 23.3, 23.4, 23.5
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger_adapter

from ..core.quality_scorer import QualityScorer, get_scorer
from ..models import DuplicateGroup, MediaFile, OperationFile
from ..stores.task_store import TaskStore, get_task_store
from .errors import OperationLogPersistenceError, WhitelistPersistenceError

logger = get_biz_logger_adapter(__name__)


def _bootstrap_module():
    return import_module("services.dedup.bootstrap")


@dataclass
class FileDetail:
    """文件详情"""

    file_id: str
    path: str
    name: str
    size: int
    sha1: Optional[str] = None
    pick_code: Optional[str] = None
    resolution: Optional[str] = None
    codec: Optional[str] = None
    source: Optional[str] = None
    quality_score: float = 0.0
    is_recommended: bool = False
    is_adult: bool = False
    data_source: str = "115"

    # 评分明细
    score_breakdown: Dict[str, Any] = field(default_factory=dict)

    # 成人内容特有字段
    subtitle_type: Optional[str] = None
    mosaic_status: Optional[str] = None
    studio: Optional[str] = None

    # 普通内容特有字段
    hdr_type: Optional[str] = None
    audio_format: Optional[str] = None
    release_group: Optional[str] = None

    # 所属重复组信息
    group_id: Optional[str] = None
    group_title: Optional[str] = None

    # 缩略图 URL
    thumbnail_url: Optional[str] = None


@dataclass
class SetRecommendResult:
    """设置推荐版本结果"""

    success: bool
    file_id: str
    group_id: str
    old_recommended_id: Optional[str] = None
    new_reclaimable_size: int = 0
    message: str = ""


@dataclass
class CleanFileResult:
    """清理单个文件结果"""

    success: bool
    file_id: str
    action: str
    released_size: int = 0
    target_path: Optional[str] = None
    error_message: Optional[str] = None
    error_code: str = ""


class FileOpsService:
    """单文件操作服务"""

    def __init__(
        self,
        task_store: Optional[TaskStore] = None,
        quality_scorer: Optional[QualityScorer] = None,
        operation_log_store: Optional[Any] = None,
    ) -> None:
        self._task_store = task_store or get_task_store()
        self._quality_scorer = quality_scorer or get_scorer()
        self._operation_log_store = operation_log_store

    async def get_file_detail(
        self,
        file_id: str,
        task_id: Optional[str] = None,
    ) -> Optional[FileDetail]:
        """获取文件详情（含评分明细）

        Args:
            file_id: 文件 ID
            task_id: 任务 ID，可选

        Returns:
            文件详情，不存在返回 None

        Validates: Requirements 23.4
        """
        # 查找文件
        file, group = await self._find_file(file_id, task_id)
        if file is None:
            return None

        # 计算评分明细
        score, breakdown = self._quality_scorer.score(file)

        return FileDetail(
            file_id=file.file_id,
            path=file.path,
            name=file.name,
            size=file.size,
            sha1=file.sha1,
            pick_code=file.pick_code,
            resolution=file.resolution,
            codec=file.codec,
            source=file.source,
            quality_score=score,
            is_recommended=file.is_recommended,
            is_adult=file.is_adult,
            data_source=file.data_source,
            score_breakdown=breakdown,
            subtitle_type=file.subtitle_type,
            mosaic_status=file.mosaic_status,
            studio=file.studio,
            hdr_type=file.hdr_type,
            audio_format=file.audio_format,
            release_group=file.release_group,
            group_id=group.group_id if group else None,
            group_title=group.media_title if group else None,
            thumbnail_url=self._get_thumbnail_url(file),
        )

    async def set_recommended(
        self,
        file_id: str,
        task_id: Optional[str] = None,
    ) -> SetRecommendResult:
        """将文件设为推荐保留版本

        Args:
            file_id: 文件 ID
            task_id: 任务 ID，可选

        Returns:
            设置结果

        Validates: Requirements 23.1, 23.5
        """
        # 查找文件和所属组
        file, group = await self._find_file(file_id, task_id)
        if file is None or group is None:
            return SetRecommendResult(
                success=False,
                file_id=file_id,
                group_id="",
                message="文件不存在",
            )

        # 记录旧的推荐文件
        old_recommended_id = group.recommended_file_id

        # 如果已经是推荐版本，无需操作
        if file.is_recommended:
            return SetRecommendResult(
                success=True,
                file_id=file_id,
                group_id=group.group_id,
                old_recommended_id=old_recommended_id,
                new_reclaimable_size=group.reclaimable_size,
                message="文件已是推荐版本",
            )

        # 更新推荐状态
        for f in group.files:
            f.is_recommended = f.file_id == file_id

        group.recommended_file_id = file_id

        # 重新计算可释放空间
        total_size = sum(f.size for f in group.files)
        new_reclaimable_size = total_size - file.size
        group.reclaimable_size = new_reclaimable_size

        logger.ok(
            "✅ 设置推荐版本：已更新重复组推荐文件。无需操作。", 组=group.group_id, 文件=file_id, 旧推荐=old_recommended_id, 新可释放字节=new_reclaimable_size
        )

        return SetRecommendResult(
            success=True,
            file_id=file_id,
            group_id=group.group_id,
            old_recommended_id=old_recommended_id,
            new_reclaimable_size=new_reclaimable_size,
            message="已设为推荐版本",
        )

    async def clean_file(
        self,
        file_id: str,
        action: str = "move",
        target_dir: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> CleanFileResult:
        """清理单个文件

        Args:
            file_id: 文件 ID
            action: 清理方式 (move/trash/delete)
            target_dir: 移动目标目录（仅 move 时需要）
            task_id: 任务 ID，可选

        Returns:
            清理结果

        Validates: Requirements 23.2
        """
        # 验证 action
        if action not in ("move", "trash", "delete"):
            return CleanFileResult(
                success=False,
                file_id=file_id,
                action=action,
                error_message=f"无效的清理方式: {action}",
                error_code="invalid_action",
            )

        # 查找文件
        file, group = await self._find_file(file_id, task_id)
        if file is None:
            return CleanFileResult(
                success=False,
                file_id=file_id,
                action=action,
                error_message="文件不存在",
                error_code="not_found",
            )

        # 不允许清理推荐版本
        if file.is_recommended:
            return CleanFileResult(
                success=False,
                file_id=file_id,
                action=action,
                error_message="不能清理推荐保留版本",
                error_code="recommended_not_cleanable",
            )

        # Execute real clean operation via Cloud115FileOps when available.
        ops = _bootstrap_module().get_cloud115_file_ops()
        if ops is None:
            logger.warn(
                "⚠️ 清理文件已拒绝：Cloud115 未配置/不可用，非 dry-run 不允许模拟成功。建议配置 CLOUD115_COOKIE 后重试。",
                file_id=file_id,
                action=action,
            )
            return CleanFileResult(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message="Cloud115 文件操作客户端不可用",
                error_code="cloud115_unavailable",
            )

        try:
            if action == "move":
                if not target_dir:
                    logger.warn(
                        "⚠️ 清理文件已拒绝：move 操作缺少目标目录 target_dir。建议在 UI 中选择目标目录后重试。",
                        file_id=file_id,
                    )
                    return CleanFileResult(
                        success=False,
                        file_id=file_id,
                        action=action,
                        released_size=0,
                        target_path=target_dir,
                        error_message="move 操作需要 target_dir",
                        error_code="target_dir_required",
                    )
                try:
                    target_cid = int(str(target_dir).strip())
                except (ValueError, TypeError):
                    return CleanFileResult(
                        success=False,
                        file_id=file_id,
                        action=action,
                        released_size=0,
                        target_path=target_dir,
                        error_message="target_dir 必须是目录 cid（整数）",
                        error_code="invalid_target_dir",
                    )
                res = await ops.move_files_batch([file_id], target_cid=target_cid)
                if res.failed_items or res.errors:
                    return CleanFileResult(
                        success=False,
                        file_id=file_id,
                        action=action,
                        released_size=0,
                        target_path=target_dir,
                        error_message=(res.errors[0] if res.errors else "移动失败"),
                    )
                logger.ok("✅ 清理文件成功：已将文件移动到目标目录。无需操作。", file_id=file_id, target_cid=target_cid)
                await self._log_clean_file_operation(file=file, action=action, target_path=target_dir or "")
                return CleanFileResult(
                    success=True,
                    file_id=file_id,
                    action=action,
                    released_size=file.size,
                    target_path=target_dir,
                )

            # trash/delete both use delete_files_batch; to_recycle differs.
            to_recycle = action == "trash"
            res = await ops.delete_files_batch([file_id], to_recycle=to_recycle)
            if res.failed_items or res.errors:
                return CleanFileResult(
                    success=False,
                    file_id=file_id,
                    action=action,
                    released_size=0,
                    error_message=(res.errors[0] if res.errors else "删除失败"),
                )
            logger.ok("✅ 清理文件成功：已完成文件清理操作。无需操作。", file_id=file_id, action=action)
            await self._log_clean_file_operation(file=file, action=action, target_path="")
            return CleanFileResult(
                success=True,
                file_id=file_id,
                action=action,
                released_size=file.size,
            )
        except OperationLogPersistenceError:
            raise
        except Exception as e:
            logger.fail(
                "❌ 清理文件失败：执行清理操作时发生异常，已返回失败结果。建议检查 115 客户端状态与错误堆栈。",
                file_id=file_id,
                action=action,
                错误=type(e).__name__,
                exc_info=True,
            )
            return CleanFileResult(
                success=False,
                file_id=file_id,
                action=action,
                released_size=0,
                target_path=target_dir,
                error_message=f"清理异常：{type(e).__name__}",
            )

    async def _log_clean_file_operation(self, *, file: MediaFile, action: str, target_path: str) -> None:
        """记录单文件真实清理操作。"""
        if self._operation_log_store is None:
            return
        try:
            await self._operation_log_store.log_operation(
                op_type=action,
                files=[
                    OperationFile(
                        file_id=file.file_id,
                        path=file.path,
                        name=file.name,
                        size=file.size,
                        original_path=file.path,
                        target_path=target_path if action == "move" else "",
                    )
                ],
                status="success",
                error_message="",
            )
        except Exception as exc:
            logger.fail(
                "❌ 操作日志写入失败：单文件清理已完成但撤销账本未保存。建议暂停继续清理并检查 operation log 存储。",
                file_id=file.file_id,
                action=action,
                错误=type(exc).__name__,
                exc_info=True,
            )
            raise OperationLogPersistenceError("operation log was not persisted") from exc

    async def add_to_whitelist(
        self,
        file_id: str,
        task_id: Optional[str] = None,
    ) -> bool:
        """将文件加入白名单

        Args:
            file_id: 文件 ID
            task_id: 任务 ID，可选

        Returns:
            是否成功

        Validates: Requirements 23.3
        """
        # 查找文件
        file, _ = await self._find_file(file_id, task_id)
        if file is None:
            return False

        # 调用白名单服务
        from .whitelist import get_whitelist_manager

        whitelist = get_whitelist_manager()
        try:
            await whitelist.add_file(file.file_id, file.path, reason=f"手动添加: {file.name}")
        except Exception as exc:
            logger.warn("⚠️ 单文件加白失败：文件加入白名单时发生异常，已停止并返回稳定错误。", file_id=file_id, exc_info=True)
            raise WhitelistPersistenceError("whitelist data could not be persisted") from exc

        logger.ok("✅ 白名单更新成功：文件已加入白名单，后续去重清理将跳过该文件。无需操作。", file_id=file_id, 路径=str(getattr(file, "path", "") or ""))

        return True

    async def add_files_to_whitelist_batch(
        self,
        file_ids: list[str],
        task_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """批量将文件加入白名单

        相比循环调用 ``add_to_whitelist``，本方法只解析一次 task / 扫描结果，
        减少重复的全局 lookup 与日志噪声；前端的"批量加白"按钮专用入口。

        Args:
            file_ids: 文件 ID 列表
            task_id: 任务 ID，可选

        Returns:
            ``{"success_count": int, "failed_count": int, "failed_ids": [str]}``
        """
        from .whitelist import get_whitelist_manager

        whitelist = get_whitelist_manager()
        success: list[str] = []
        failed: list[str] = []
        file_by_id = await self._get_file_lookup(task_id)

        for file_id in file_ids:
            file = file_by_id.get(file_id)
            if file is None:
                failed.append(file_id)
                continue
            try:
                await whitelist.add_file(file.file_id, file.path, reason=f"手动添加: {file.name}")
                success.append(file_id)
            except Exception as exc:
                logger.warn("⚠️ 批量加白失败：单个文件加入白名单时发生异常，已跳过该项继续。", file_id=file_id, exc_info=True)
                raise WhitelistPersistenceError("whitelist data could not be persisted") from exc

        if success:
            logger.ok(
                "✅ 批量加白完成：选中文件已加入白名单，后续去重清理将跳过这些文件。",
                成功数=len(success),
                失败数=len(failed),
            )

        return {
            "success_count": len(success),
            "failed_count": len(failed),
            "failed_ids": failed,
        }

    async def _get_file_lookup(self, task_id: Optional[str] = None) -> dict[str, MediaFile]:
        groups = await self._get_groups(task_id)
        if not groups:
            return {}
        return {file.file_id: file for group in groups for file in group.files}

    def _get_thumbnail_url(self, file: MediaFile) -> Optional[str]:
        """获取文件缩略图 URL

        Args:
            file: 媒体文件

        Returns:
            缩略图 URL，无则返回 None
        """
        # NOTE: 115 缩略图需要服务端调用 115 API/签名接口获取，
        # 直接拼接 URL 容易导致 UI“看似可用但实际 403/过期”的误导。
        # 为避免产生“假可用”的体验，这里明确返回 None。
        return None

    async def _find_file(
        self,
        file_id: str,
        task_id: Optional[str] = None,
    ) -> tuple[Optional[MediaFile], Optional[DuplicateGroup]]:
        """查找文件及其所属组

        Args:
            file_id: 文件 ID
            task_id: 任务 ID，可选

        Returns:
            (文件, 所属组)，不存在返回 (None, None)
        """
        # 获取扫描结果
        groups = await self._get_groups(task_id)

        if not groups:
            return None, None

        # 在所有组中查找文件
        for group in groups:
            for file in group.files:
                if file.file_id == file_id:
                    return file, group

        return None, None

    async def _get_groups(self, task_id: Optional[str] = None) -> list[DuplicateGroup] | None:
        if task_id is not None:
            if not task_id.strip():
                return None
            return await self._task_store.get_results(task_id)

        # 获取最近一次完成的任务
        latest_task = await self._task_store.get_latest_completed_task()
        if latest_task:
            return await self._task_store.get_results(latest_task.task_id)
        return None


# 全局单例
_file_ops_service: Optional[FileOpsService] = None


def get_file_ops_service() -> FileOpsService:
    """获取全局单文件操作服务实例"""
    global _file_ops_service
    if _file_ops_service is None:
        from ..stores.operation_log import get_operation_log_store

        _file_ops_service = FileOpsService(operation_log_store=get_operation_log_store())
    return _file_ops_service
