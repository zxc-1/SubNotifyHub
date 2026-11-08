"""媒体管理通知服务

复用现有 Telegram 模块，提供扫描完成、清理完成、重复检测等通知功能。

Validates: Requirements 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7
"""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Dict, Optional

from core.logging import get_biz_logger
from services.dedup.services.errors import NotifyConfigLoadError, NotifyPersistenceError

if TYPE_CHECKING:
    from services.dedup.models import (
        CleanResult,
        DuplicateMatch,
        ScanTaskStatus,
    )
    from services.dedup.services.scheduled_clean import ScheduledCleanReport

biz = get_biz_logger(__name__)


@dataclass
class NotifyConfig:
    """通知配置"""

    enabled: bool = True
    # 各事件类型的通知开关
    on_scan_complete: bool = True
    on_clean_complete: bool = True
    on_duplicate_detected: bool = True
    on_error: bool = True
    # 静默时段（可选）
    quiet_hours_start: Optional[int] = None  # 0-23
    quiet_hours_end: Optional[int] = None  # 0-23

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NotifyConfig":
        if not isinstance(data, dict):
            raise ValueError("notify config must be a JSON object")

        values = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        for key in (
            "enabled",
            "on_scan_complete",
            "on_clean_complete",
            "on_duplicate_detected",
            "on_error",
        ):
            if key in values and type(values[key]) is not bool:
                raise ValueError(f"notify config field {key} must be bool")

        for key in ("quiet_hours_start", "quiet_hours_end"):
            value = values.get(key)
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 23:
                raise ValueError(f"notify config field {key} must be an hour between 0 and 23")

        return cls(**values)

    @classmethod
    def from_json(cls, json_str: str) -> "NotifyConfig":
        return cls.from_dict(json.loads(json_str))


def _clone_notify_config(config: NotifyConfig) -> NotifyConfig:
    return NotifyConfig.from_dict(config.to_dict())


def _telegram_notifier_accepts_settings(notifier_cls: type[Any]) -> bool:
    try:
        signature = inspect.signature(notifier_cls)
    except (TypeError, ValueError):
        return True
    return any(parameter.kind is inspect.Parameter.VAR_KEYWORD or name == "settings" for name, parameter in signature.parameters.items())


class DedupNotifier:
    """媒体管理通知服务

    复用现有 Telegram 模块，提供：
    - 扫描完成通知
    - 清理完成通知
    - 重复检测通知
    - 错误通知
    - 通知配置管理
    """

    # 配置存储键
    CONFIG_KEY = "dedup_notify_config"

    def __init__(
        self,
        config_path: Optional[str] = None,
        telegram_token: Optional[str] = None,
        telegram_chat_id: Optional[str] = None,
    ):
        """初始化通知服务

        Args:
            config_path: 配置文件路径（可选）
            telegram_token: Telegram Bot Token（可选，默认从设置读取）
            telegram_chat_id: Telegram Chat ID（可选，默认从设置读取）
        """
        self._config_path = Path(config_path) if config_path else None
        self._config: Optional[NotifyConfig] = None
        self._loaded = False

        # Telegram 配置
        self._token = telegram_token
        self._chat_id = telegram_chat_id
        self._token_is_override = telegram_token is not None
        self._chat_id_is_override = telegram_chat_id is not None

        # 延迟加载设置
        self._settings_loaded = False

    def _ensure_settings(self) -> None:
        """确保 Telegram 设置已加载"""
        if self._token_is_override and self._chat_id_is_override:
            self._settings_loaded = True
            return

        try:
            from settings.runtime import get_settings

            s = get_settings()
            if not self._token_is_override:
                self._token = getattr(s, "TG_BOT_TOKEN", None)
            if not self._chat_id_is_override:
                self._chat_id = getattr(s, "TG_CHAT_ID", None)
            self._settings_loaded = True
        except Exception as e:
            biz.warn_once(
                "⚠️ 加载 Telegram 设置失败：本次将继续使用当前进程内配置，未配置时通知功能将自动跳过。建议：请检查 TG_BOT_TOKEN 与 TG_CHAT_ID 配置。",
                exc=e,
            )

    async def get_config(self) -> NotifyConfig:
        """获取通知配置

        Returns:
            当前通知配置
        """
        if not self._loaded:
            await self._load_config()
        return _clone_notify_config(self._config or NotifyConfig())

    async def update_config(self, config: NotifyConfig) -> None:
        """更新通知配置

        Args:
            config: 新的通知配置
        """
        stored_config = _clone_notify_config(config)
        await self._save_config(stored_config)
        self._config = stored_config

    async def notify_scan_complete(self, result: "ScanTaskStatus") -> bool:
        """通知扫描完成

        Args:
            result: 扫描任务状态

        Returns:
            是否发送成功
        """
        config = await self.get_config()
        if not config.enabled or not config.on_scan_complete:
            biz.detail("ℹ️ 扫描完成通知已禁用")
            return False

        if self._is_quiet_hours(config):
            biz.detail("ℹ️ 当前处于静默时段，跳过通知")
            return False

        message = self._format_scan_message(result)
        return await self._send_telegram(message)

    async def notify_clean_complete(self, result: "CleanResult") -> bool:
        """通知清理完成

        Args:
            result: 清理结果

        Returns:
            是否发送成功
        """
        config = await self.get_config()
        if not config.enabled or not config.on_clean_complete:
            biz.detail("ℹ️ 清理完成通知已禁用")
            return False

        if self._is_quiet_hours(config):
            biz.detail("ℹ️ 当前处于静默时段，跳过通知")
            return False

        message = self._format_clean_message(result)
        return await self._send_telegram(message)

    async def notify_scheduled_clean(self, report: "ScheduledCleanReport") -> bool:
        """通知定时自动清理的结果：清理了多少、跳过了哪些文件和原因。

        和手动清理共用「清理完成」开关与静默时段。
        """
        config = await self.get_config()
        if not config.enabled or not config.on_clean_complete:
            biz.detail("ℹ️ 清理完成通知已禁用")
            return False

        if self._is_quiet_hours(config):
            biz.detail("ℹ️ 当前处于静默时段，跳过通知")
            return False

        return await self._send_telegram(self._format_scheduled_clean_message(report))

    async def notify_duplicate_detected(self, match: "DuplicateMatch") -> bool:
        """通知检测到重复

        Args:
            match: 重复匹配结果

        Returns:
            是否发送成功
        """
        config = await self.get_config()
        if not config.enabled or not config.on_duplicate_detected:
            biz.detail("ℹ️ 重复检测通知已禁用")
            return False

        if self._is_quiet_hours(config):
            biz.detail("ℹ️ 当前处于静默时段，跳过通知")
            return False

        message = self._format_duplicate_message(match)
        return await self._send_telegram(message)

    async def notify_error(self, error_type: str, error_message: str) -> bool:
        """通知错误

        Args:
            error_type: 错误类型
            error_message: 错误消息

        Returns:
            是否发送成功
        """
        config = await self.get_config()
        if not config.enabled or not config.on_error:
            biz.detail("ℹ️ 错误通知已禁用")
            return False

        # 错误通知不受静默时段限制
        message = self._format_error_message(error_type, error_message)
        return await self._send_telegram(message)

    def _format_scan_message(self, result: "ScanTaskStatus") -> str:
        """格式化扫描完成消息

        Args:
            result: 扫描任务状态

        Returns:
            格式化的消息文本（Markdown）
        """
        status_emoji = "✅" if result.status == "completed" else "❌"
        status_text = {
            "completed": "完成",
            "failed": "失败",
            "cancelled": "已取消",
        }.get(result.status, result.status)

        lines = [
            f"{status_emoji} *媒体扫描{status_text}*",
            "",
            "📊 扫描统计：",
            f"  • 已扫描文件：{result.scanned_count}",
            f"  • 发现重复组：{result.duplicate_groups}",
            f"  • 重复文件数：{result.duplicate_files}",
            f"  • 可释放空间：{self._format_size(result.reclaimable_size)}",
        ]

        if result.error_message:
            lines.extend(
                [
                    "",
                    f"⚠️ 错误信息：{result.error_message}",
                ]
            )

        if result.failed_files:
            lines.extend(
                [
                    "",
                    f"❌ 失败文件数：{len(result.failed_files)}",
                ]
            )

        return "\n".join(lines)

    def _format_clean_message(self, result: "CleanResult") -> str:
        """格式化清理完成消息

        Args:
            result: 清理结果

        Returns:
            格式化的消息文本（Markdown）
        """
        if result.is_dry_run:
            title = "🔍 *清理预览完成*"
        else:
            title = "🧹 *清理操作完成*"

        lines = [
            title,
            "",
            "📊 清理统计：",
            f"  • 成功：{result.success_count} 个文件",
            f"  • 失败：{result.failed_count} 个文件",
            f"  • 跳过：{result.skipped_count} 个文件",
            f"  • 释放空间：{self._format_size(result.released_size)}",
        ]

        if result.failed_files:
            lines.extend(
                [
                    "",
                    "❌ 失败文件：",
                ]
            )
            for f in result.failed_files[:5]:  # 最多显示 5 个
                path = f.get("path", "未知")
                reason = f.get("reason", "未知原因")
                lines.append(f"  • {path}: {reason}")
            if len(result.failed_files) > 5:
                lines.append(f"  ... 还有 {len(result.failed_files) - 5} 个")

        return "\n".join(lines)

    def _format_scheduled_clean_message(self, report: "ScheduledCleanReport") -> str:
        """格式化定时清理结果：跳过的文件按原因分组，每组最多列 5 个，最多列 6 种原因。"""
        from services.dedup.services.scheduled_clean import clip_head, clip_tail, group_by_reason

        title = "🧹 *定时清理完成*" if report.cleaned or not report.skipped else "⚠️ *定时清理：没有可以清理的文件*"
        lines = [
            title,
            "",
            "📊 清理统计：",
            f"  • 选中：{report.selected} 个文件",
            f"  • 已清理：{report.cleaned} 个（{self._format_size(report.cleaned_bytes)}）",
            f"  • 跳过：{len(report.skipped)} 个",
        ]
        if not report.skipped:
            return "\n".join(lines)

        lines.extend(["", "⏭️ 跳过的文件（不能安全清理，没有动）："])
        groups = group_by_reason(report.skipped)
        for reason, entries in groups[:6]:
            lines.append(f"  • {clip_head(reason, 50)}（{len(entries)} 个）")
            lines.extend(f"      {clip_tail(entry.name, 60)}" for entry in entries[:5])
            if len(entries) > 5:
                lines.append(f"      …还有 {len(entries) - 5} 个")
        if len(groups) > 6:
            rest = sum(len(entries) for _reason, entries in groups[6:])
            lines.append(f"  …另有 {len(groups) - 6} 种原因，共 {rest} 个文件")
        lines.extend(["", "可以在「媒体管理 → 重复清理」查看这些文件。"])
        return "\n".join(lines)

    def _format_duplicate_message(self, match: "DuplicateMatch") -> str:
        """格式化重复检测消息

        Args:
            match: 重复匹配结果

        Returns:
            格式化的消息文本（Markdown）
        """
        action_emoji = {
            "keep_new": "🆕",
            "keep_existing": "📁",
            "keep_both": "📂",
            "pending": "⏳",
        }.get(match.recommended_action, "❓")

        action_text = {
            "keep_new": "保留新版本",
            "keep_existing": "保留现有版本",
            "keep_both": "保留两者",
            "pending": "待确认",
        }.get(match.recommended_action, "未知")

        lines = [
            "🔔 *检测到重复文件*",
            "",
            "📄 新文件：",
            f"  • 路径：{match.new_file.path}",
            f"  • 大小：{self._format_size(match.new_file.size)}",
            f"  • 评分：{match.new_score:.1f}",
            "",
            "📁 现有文件：",
            f"  • 路径：{match.existing_file.path}",
            f"  • 大小：{self._format_size(match.existing_file.size)}",
            f"  • 评分：{match.existing_score:.1f}",
            "",
            f"📊 匹配类型：{match.match_type}",
            f"📈 评分差异：{match.score_diff:.1f}",
            f"{action_emoji} 建议操作：{action_text}",
        ]

        return "\n".join(lines)

    def _format_error_message(self, error_type: str, error_message: str) -> str:
        """格式化错误消息

        Args:
            error_type: 错误类型
            error_message: 错误消息

        Returns:
            格式化的消息文本（Markdown）
        """
        lines = [
            "❌ *媒体管理错误*",
            "",
            f"类型：{error_type}",
            f"详情：{error_message[:500]}",  # 限制长度
        ]

        return "\n".join(lines)

    def _format_size(self, size_bytes: int) -> str:
        """格式化文件大小

        Args:
            size_bytes: 字节数

        Returns:
            人类可读的大小字符串
        """
        if size_bytes < 0:
            return "0 B"

        units = ["B", "KB", "MB", "GB", "TB"]
        unit_index = 0
        size = float(size_bytes)

        while size >= 1024 and unit_index < len(units) - 1:
            size /= 1024
            unit_index += 1

        if unit_index == 0:
            return f"{int(size)} {units[unit_index]}"
        return f"{size:.2f} {units[unit_index]}"

    def _is_quiet_hours(self, config: NotifyConfig) -> bool:
        """检查是否处于静默时段

        Args:
            config: 通知配置

        Returns:
            是否处于静默时段
        """
        if config.quiet_hours_start is None or config.quiet_hours_end is None:
            return False

        from datetime import datetime, timezone

        current_hour = datetime.now(timezone.utc).hour

        start = config.quiet_hours_start
        end = config.quiet_hours_end

        if start <= end:
            # 正常时段，如 22:00 - 08:00 表示为 start=22, end=8
            # 但这种情况下 start > end，所以这里是 start <= end 的情况
            # 例如 start=8, end=18 表示 8:00-18:00 静默
            return start <= current_hour < end
        else:
            # 跨午夜时段，如 start=22, end=8 表示 22:00-08:00 静默
            return current_hour >= start or current_hour < end

    async def _send_telegram(self, message: str) -> bool:
        """发送 Telegram 消息

        Args:
            message: 消息内容

        Returns:
            是否发送成功
        """
        self._ensure_settings()

        if not self._token or not self._chat_id:
            biz.warn(
                "⚠️ Telegram token/chat_id 未配置，无法发送通知：详情见字段。",
                stage="notify",
                channel="telegram",
                reason="missing_config",
            )
            return False

        try:
            # 复用现有的 Telegram 通知模块
            from domain.models import NotificationContent
            from notifier.telegram import TelegramNotifier

            settings = SimpleNamespace(TG_BOT_TOKEN=self._token, TG_CHAT_ID=self._chat_id)
            if _telegram_notifier_accepts_settings(TelegramNotifier):
                notifier = TelegramNotifier(settings=settings)
            else:
                notifier = TelegramNotifier()
            content = NotificationContent(text=message)
            await notifier.send(content)

            biz.ok("✅ Telegram 通知发送成功")
            return True
        except Exception as e:
            biz.fail(
                f"❌ Telegram 通知发送失败：本次通知未送达，已返回失败结果。建议：请检查机器人配置、chat_id 与网络状态后重试。错误={e}。",
                exc_info=True,
            )
            return False

    async def _load_config(self) -> None:
        """加载配置"""
        if not self._config_path or not self._config_path.exists():
            self._config = NotifyConfig()
            self._loaded = True
            return

        try:
            content = await asyncio.to_thread(self._config_path.read_text, encoding="utf-8")
            data = json.loads(content)
            self._config = NotifyConfig.from_dict(data)
            self._loaded = True
        except Exception as e:
            biz.warn_once(
                "⚠️ 加载通知配置失败：未使用默认配置掩盖失败状态。建议：请检查通知配置文件格式或文件权限后重试。",
                exc=e,
            )
            self._loaded = False
            self._config = None
            raise NotifyConfigLoadError("notify config could not be loaded") from e

    async def _save_config(self, config: NotifyConfig) -> None:
        """保存配置"""
        if not self._config_path:
            return

        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            content = config.to_json()
            tmp_path = self._config_path.with_name(f".{self._config_path.name}.tmp")
            await asyncio.to_thread(tmp_path.write_text, content, encoding="utf-8")
            await asyncio.to_thread(tmp_path.replace, self._config_path)
        except Exception as e:
            if "tmp_path" in locals():
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError as cleanup_exc:
                    biz.warn_once(
                        "⚠️ 清理通知配置临时文件失败：保存配置已失败，临时文件可能残留。建议：检查目录权限并手动清理残留 .tmp 文件。",
                        exc=cleanup_exc,
                    )
            biz.warn_once(
                "⚠️ 保存通知配置失败：新配置未落盘，重启后不会保留。建议：请检查目录权限或磁盘状态后重试。",
                exc=e,
            )
            raise NotifyPersistenceError("notify config was not persisted") from e

    def clear_cache(self) -> None:
        """清除缓存，强制下次重新加载"""
        self._loaded = False
        self._config = None


# 全局单例
_notifier: Optional[DedupNotifier] = None


def _default_config_path() -> str | None:
    try:
        from ..stores.config_store import get_default_config_path

        return str(get_default_config_path().parent / "dedup_notify_config.json")
    except Exception:
        return None


def get_dedup_notifier(config_path: Optional[str] = None) -> DedupNotifier:
    """获取通知服务单例

    Args:
        config_path: 配置文件路径（可选）

    Returns:
        通知服务实例
    """
    global _notifier
    if _notifier is None:
        _notifier = DedupNotifier(config_path or _default_config_path())
    return _notifier
