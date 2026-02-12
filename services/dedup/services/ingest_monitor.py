"""入库监控服务

与 Emby Webhook 集成，实时检测新入库文件的重复情况。

Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Literal, Optional

from services.dedup.models import (
    DuplicateMatch,
    MediaFile,
    MonitorConfig,
    MonitorLog,
)


@dataclass
class LogActionResult:
    """监控记录操作结果"""
    success: bool
    log_id: str
    action: str
    message: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None
    affected_files: Optional[List[str]] = None


@dataclass
class BatchLogActionResult:
    """批量监控记录操作结果"""
    success_count: int
    failed_count: int
    results: List[LogActionResult]


class IngestMonitor:
    """入库监控服务 - 与 Emby Webhook 集成
    
    功能：
    - 监控新入库文件
    - 检测重复文件
    - 根据策略自动处理或通知
    - 记录监控日志
    """
    
    def __init__(
        self,
        scorer: Any = None,
        config_store: Any = None,
        notifier: Any = None,
    ):
        """初始化入库监控服务
        
        Args:
            scorer: 质量评分器（可选）
            config_store: 配置存储（可选）
            notifier: 通知服务（可选）
        """
        self._scorer = scorer
        self._config_store = config_store
        self._notifier = notifier
        
        # 内存存储
        self._config = MonitorConfig()
        self._logs: List[MonitorLog] = []
        self._known_files: Dict[str, MediaFile] = {}  # media_id -> file
        
        # 回调函数
        self._on_duplicate_detected: Optional[Callable[[DuplicateMatch], None]] = None
    
    async def get_config(self) -> MonitorConfig:
        """获取监控配置
        
        Returns:
            当前监控配置
        """
        if self._config_store:
            try:
                data = await self._config_store.get("monitor_config")
                if data:
                    self._config = MonitorConfig.from_dict(data)
            except Exception:
                pass
        return self._config
    
    async def update_config(self, config: MonitorConfig) -> None:
        """更新监控配置
        
        Args:
            config: 新的监控配置
        """
        self._config = config
        if self._config_store:
            try:
                await self._config_store.set("monitor_config", config.to_dict())
            except Exception:
                pass

    async def on_media_added(self, event: Dict[str, Any]) -> Optional[DuplicateMatch]:
        """处理 Emby 媒体添加事件
        
        由 webhook.py 调用，检测新入库文件是否重复。
        
        Args:
            event: Emby webhook 事件数据
            
        Returns:
            重复匹配结果，如果没有重复则返回 None
        """
        if not self._config.enabled:
            return None
        
        # 从事件中提取文件信息
        file = self._extract_file_from_event(event)
        if not file:
            return None
        
        # 检查重复
        match = await self.check_duplicate(file.path, file.name, file)
        if not match:
            # 记录为新文件
            if file.media_id:
                self._known_files[file.media_id] = file
            return None
        
        # 记录日志
        await self._log_detection(match)
        
        # 根据策略处理
        await self._auto_process(match)
        
        # 通知
        if self._notifier and self._config.strategy == "notify":
            await self._notify_duplicate(match)
        
        # 触发回调
        if self._on_duplicate_detected:
            self._on_duplicate_detected(match)
        
        return match
    
    def _extract_file_from_event(self, event: Dict[str, Any]) -> Optional[MediaFile]:
        """从 Emby webhook 事件中提取文件信息"""
        try:
            item = event.get("Item", {})
            path = item.get("Path", "")
            name = item.get("Name", "") or path.split("/")[-1] if path else ""
            
            if not path:
                return None
            
            # 获取 TMDB ID，确保正确处理 None 和空字符串
            tmdb_id = item.get("ProviderIds", {}).get("Tmdb")
            media_id = str(tmdb_id) if tmdb_id else None
            
            return MediaFile(
                file_id=str(item.get("Id", uuid.uuid4())),
                path=path,
                name=name,
                size=item.get("Size", 0) or 0,
                media_id=media_id,
            )
        except Exception:
            return None

    async def check_duplicate(
        self,
        path: str,
        name: str,
        file: Optional[MediaFile] = None,
    ) -> Optional[DuplicateMatch]:
        """检查文件是否重复
        
        Args:
            path: 文件路径
            name: 文件名
            file: 媒体文件对象（可选）
            
        Returns:
            重复匹配结果，如果没有重复则返回 None
        """
        if file is None:
            file = MediaFile(
                file_id=str(uuid.uuid4()),
                path=path,
                name=name,
                size=0,
            )
        
        # 提取媒体标识
        media_id = file.media_id
        if not media_id:
            # 尝试从文件名提取
            media_id = self._extract_media_id(name)
            file.media_id = media_id
        
        if not media_id:
            return None
        
        # 查找已存在的文件
        existing = self._known_files.get(media_id)
        if not existing:
            # 记录新文件
            self._known_files[media_id] = file
            return None
        
        # 计算评分
        new_score = 0.0
        existing_score = 0.0
        
        if self._scorer:
            new_score, _ = self._scorer.score(file)
            existing_score, _ = self._scorer.score(existing)
        
        # 确定推荐操作
        score_diff = new_score - existing_score
        if score_diff > self._config.score_threshold * 10:
            recommended = "keep_new"
        elif score_diff < -self._config.score_threshold * 10:
            recommended = "keep_existing"
        else:
            recommended = "pending"
        
        return DuplicateMatch(
            new_file=file,
            existing_file=existing,
            new_score=new_score,
            existing_score=existing_score,
            score_diff=score_diff,
            match_type="exact",
            similarity=1.0,
            recommended_action=recommended,
        )

    def _extract_media_id(self, name: str) -> Optional[str]:
        """从文件名提取媒体标识"""
        import re
        
        # 尝试提取番号（成人内容）
        # 注意：FC2-PPV 必须在通用模式之前，否则会被错误匹配
        adult_patterns = [
            r"(FC2-PPV-\d+)",           # FC2-PPV-1234567（优先匹配）
            r"(\d{6}[-_]\d{3})",        # 123456-123
            r"([A-Z]{2,6}-?\d{3,5})",   # ABC-123, SSIS-123
        ]
        
        for pattern in adult_patterns:
            match = re.search(pattern, name, re.IGNORECASE)
            if match:
                return match.group(1).upper()
        
        return None
    
    async def get_logs(self, limit: int = 50) -> List[MonitorLog]:
        """获取监控日志
        
        Args:
            limit: 返回的最大日志数量
            
        Returns:
            监控日志列表（按时间倒序）
        """
        # 按时间倒序排序
        sorted_logs = sorted(
            self._logs,
            key=lambda x: x.timestamp,
            reverse=True,
        )
        return sorted_logs[:limit]
    
    async def _log_detection(self, match: DuplicateMatch) -> None:
        """记录检测日志"""
        log = MonitorLog(
            log_id=str(uuid.uuid4()),
            timestamp=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            file_path=match.new_file.path,
            file_name=match.new_file.name,
            media_id=match.new_file.media_id,
            duplicate_of=match.existing_file.path,
            new_score=match.new_score,
            existing_score=match.existing_score,
            result="detected",
        )
        self._logs.append(log)
        
        # 限制日志数量
        if len(self._logs) > 1000:
            self._logs = self._logs[-500:]

    async def _auto_process(self, match: DuplicateMatch) -> None:
        """根据策略自动处理"""
        strategy = self._config.strategy
        
        if strategy == "notify":
            # 仅通知，不自动处理
            pass
        elif strategy == "merge":
            # 自动合并（保留最佳版本）
            if match.new_score > match.existing_score:
                # 新版本更好，替换旧版本
                self._known_files[match.new_file.media_id] = match.new_file
                self._update_log_result(match, "merged")
            else:
                # 旧版本更好，忽略新版本
                self._update_log_result(match, "kept_existing")
        elif strategy == "keep_best":
            # 保留最佳版本
            if match.new_score > match.existing_score:
                self._known_files[match.new_file.media_id] = match.new_file
                self._update_log_result(match, "kept_new")
            else:
                self._update_log_result(match, "kept_existing")
        elif strategy == "pending":
            # 加入待确认队列
            self._update_log_result(match, "pending")
    
    def _update_log_result(self, match: DuplicateMatch, result: str) -> None:
        """更新日志结果"""
        for log in reversed(self._logs):
            if log.file_path == match.new_file.path:
                log.result = result
                log.action_taken = result
                break
    
    async def _notify_duplicate(self, match: DuplicateMatch) -> None:
        """通过 Telegram 通知重复检测结果"""
        if not self._notifier:
            return
        
        try:
            await self._notifier.notify_duplicate_detected(match)
        except Exception:
            pass
    
    def set_on_duplicate_detected(
        self,
        callback: Callable[[DuplicateMatch], None],
    ) -> None:
        """设置重复检测回调"""
        self._on_duplicate_detected = callback
    
    def add_known_file(self, file: MediaFile) -> None:
        """添加已知文件（用于初始化）"""
        if file.media_id:
            self._known_files[file.media_id] = file
    
    def clear_known_files(self) -> None:
        """清除已知文件缓存"""
        self._known_files.clear()
    
    def clear_logs(self) -> None:
        """清除日志"""
        self._logs.clear()
    
    # =========================================================================
    # 单条记录处理方法 (Requirement 24)
    # =========================================================================
    
    def _find_log_by_id(self, log_id: str) -> Optional[MonitorLog]:
        """根据 ID 查找日志记录"""
        for log in self._logs:
            if log.log_id == log_id:
                return log
        return None
    
    async def get_log_by_id(self, log_id: str) -> Optional[MonitorLog]:
        """获取单条监控日志
        
        Args:
            log_id: 日志 ID
            
        Returns:
            监控日志，如果不存在则返回 None
        """
        return self._find_log_by_id(log_id)
    
    async def merge_versions(self, log_id: str) -> LogActionResult:
        """合并版本 - 保留两个版本
        
        Requirements: 24.1
        
        Args:
            log_id: 日志 ID
            
        Returns:
            操作结果
        """
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="merge",
                message=f"日志记录 {log_id} 不存在",
            )
        
        old_status = log.result
        
        # 合并版本：两个文件都保留
        # 更新日志状态
        log.result = "merged"
        log.action_taken = "merge_versions"
        
        return LogActionResult(
            success=True,
            log_id=log_id,
            action="merge",
            message="已合并版本，两个文件都保留",
            old_status=old_status,
            new_status="merged",
            affected_files=[log.file_path, log.duplicate_of] if log.duplicate_of else [log.file_path],
        )
    
    async def keep_new(self, log_id: str) -> LogActionResult:
        """保留新版 - 标记保留新入库的文件
        
        Requirements: 24.2
        
        Args:
            log_id: 日志 ID
            
        Returns:
            操作结果
        """
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="keep_new",
                message=f"日志记录 {log_id} 不存在",
            )
        
        old_status = log.result
        
        # 保留新版：更新已知文件为新文件
        if log.media_id and log.file_path:
            # 创建新文件对象
            new_file = MediaFile(
                file_id=str(uuid.uuid4()),
                path=log.file_path,
                name=log.file_name,
                size=0,
                media_id=log.media_id,
            )
            self._known_files[log.media_id] = new_file
        
        # 更新日志状态
        log.result = "kept_new"
        log.action_taken = "keep_new"
        
        return LogActionResult(
            success=True,
            log_id=log_id,
            action="keep_new",
            message="已保留新版本",
            old_status=old_status,
            new_status="kept_new",
            affected_files=[log.file_path],
        )
    
    async def keep_old(self, log_id: str) -> LogActionResult:
        """保留旧版 - 标记保留原有的文件
        
        Requirements: 24.3
        
        Args:
            log_id: 日志 ID
            
        Returns:
            操作结果
        """
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="keep_old",
                message=f"日志记录 {log_id} 不存在",
            )
        
        old_status = log.result
        
        # 保留旧版：不需要更新已知文件（已经是旧文件）
        # 更新日志状态
        log.result = "kept_existing"
        log.action_taken = "keep_old"
        
        return LogActionResult(
            success=True,
            log_id=log_id,
            action="keep_old",
            message="已保留旧版本",
            old_status=old_status,
            new_status="kept_existing",
            affected_files=[log.duplicate_of] if log.duplicate_of else [],
        )
    
    async def ignore_log(self, log_id: str) -> LogActionResult:
        """忽略 - 不做任何处理
        
        Requirements: 24.4
        
        Args:
            log_id: 日志 ID
            
        Returns:
            操作结果
        """
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="ignore",
                message=f"日志记录 {log_id} 不存在",
            )
        
        old_status = log.result
        
        # 忽略：只更新状态
        log.result = "ignored"
        log.action_taken = "ignore"
        
        return LogActionResult(
            success=True,
            log_id=log_id,
            action="ignore",
            message="已忽略该记录",
            old_status=old_status,
            new_status="ignored",
        )
    
    async def batch_process_logs(
        self,
        log_ids: List[str],
        action: Literal["merge", "keep_new", "keep_old", "ignore"],
    ) -> BatchLogActionResult:
        """批量处理监控记录
        
        Requirements: 24.6
        
        Args:
            log_ids: 日志 ID 列表
            action: 操作类型
            
        Returns:
            批量操作结果
        """
        results: List[LogActionResult] = []
        success_count = 0
        failed_count = 0
        
        # 根据操作类型选择处理方法
        action_methods = {
            "merge": self.merge_versions,
            "keep_new": self.keep_new,
            "keep_old": self.keep_old,
            "ignore": self.ignore_log,
        }
        
        method = action_methods.get(action)
        if not method:
            return BatchLogActionResult(
                success_count=0,
                failed_count=len(log_ids),
                results=[
                    LogActionResult(
                        success=False,
                        log_id=log_id,
                        action=action,
                        message=f"不支持的操作类型: {action}",
                    )
                    for log_id in log_ids
                ],
            )
        
        # 逐个处理
        for log_id in log_ids:
            result = await method(log_id)
            results.append(result)
            if result.success:
                success_count += 1
            else:
                failed_count += 1
        
        return BatchLogActionResult(
            success_count=success_count,
            failed_count=failed_count,
            results=results,
        )
    
    async def get_pending_logs(self, limit: int = 50) -> List[MonitorLog]:
        """获取待处理的监控日志
        
        Args:
            limit: 返回的最大日志数量
            
        Returns:
            待处理的监控日志列表（按时间倒序）
        """
        pending_logs = [
            log for log in self._logs
            if log.result in ("detected", "pending")
        ]
        # 按时间倒序排序
        sorted_logs = sorted(
            pending_logs,
            key=lambda x: x.timestamp,
            reverse=True,
        )
        return sorted_logs[:limit]


# 全局单例
_ingest_monitor: Optional[IngestMonitor] = None


def get_ingest_monitor() -> IngestMonitor:
    """获取入库监控服务单例"""
    global _ingest_monitor
    if _ingest_monitor is None:
        _ingest_monitor = IngestMonitor()
    return _ingest_monitor
