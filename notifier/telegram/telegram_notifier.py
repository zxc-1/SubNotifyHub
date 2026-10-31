from __future__ import annotations

import asyncio
import inspect
from typing import Any

from core.logging import get_biz_logger
from domain.models import NotificationContent
from ports.telegram import TelegramCaller
from settings.runtime import get_settings
from settings.timeouts import TimeoutCategory, get_timeout

from ..errors import PermanentNotifyError, unsent_remainder
from ..notifiers.base import Notifier
from ..notifiers.registry import register
from . import telegram_fallback_caller, telegram_send_pipeline
from .flow_types import TelegramSendContext

biz = get_biz_logger(__name__)


@register("telegram")
class TelegramNotifier(Notifier):
    def __init__(self, settings: Any | None = None, *, deps: dict | None = None) -> None:
        s = settings or get_settings()
        self._token = getattr(s, "TG_BOT_TOKEN", None)
        self._chat_id = getattr(s, "TG_CHAT_ID", None)
        self._parse_mode = (getattr(s, "TG_PARSE_MODE", "") or "").strip() or None

        self._tg: TelegramCaller | None = None
        if deps:
            self.set_deps(deps)

    def set_deps(self, deps: dict) -> None:
        for k in ("tg", "telegram", "telegram_caller", "tg_caller"):
            v = deps.get(k) if isinstance(deps, dict) else None
            if v is not None:
                self._tg = v  # type: ignore[assignment]
                break

    def _has_required_config(self) -> bool:
        if not self._token or not self._chat_id:
            biz.fail(
                "❌ Telegram 发送失败：未配置 TG_BOT_TOKEN 或 TG_CHAT_ID，无法发送消息。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "请补齐配置后重启服务或触发配置热重载。",
                阶段="发送通知",
                是否已配置Token=bool(self._token),
                是否已配置ChatID=bool(self._chat_id),
                原因="缺少配置",
                reason="missing_config",
            )
            raise PermanentNotifyError("Telegram notifier missing TG_BOT_TOKEN or TG_CHAT_ID")
        return True

    def _ensure_caller(self) -> bool:
        if self._tg is not None:
            return True
        token = str(self._token or "").strip()
        if not token:
            biz.fail(
                "❌ Telegram 发送失败：未配置 TG_BOT_TOKEN，无法初始化 Telegram 调用器。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "请设置 TG_BOT_TOKEN 后重启服务或热重载。",
                阶段="初始化TG调用器",
                是否已配置Token=bool(self._token),
                原因="缺少Token",
                reason="missing_token",
            )
            raise PermanentNotifyError("Telegram notifier missing TG_BOT_TOKEN")
        self._tg = telegram_fallback_caller.LocalTelegramFallbackCaller(
            token,
            timeout=get_timeout(TimeoutCategory.HTTP_LONG),
        )
        biz.warn(
            "⚠️ 未注入 TG caller：已回退到本地 caller（仅依赖 TG_BOT_TOKEN），功能可用但不保证与主调用器完全一致。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查依赖注入/启动顺序",
            阶段="初始化TG调用器",
            回退="本地caller",
            原因="依赖未注入",
            reason="local_caller_fallback",
        )
        return True

    def normalize_send_input(self, content: NotificationContent) -> TelegramSendContext | None:
        if not self._has_required_config() or not self._ensure_caller():
            return None
        return telegram_send_pipeline.normalize_send_input(self, content)

    def build_send_chunks(self, ctx: TelegramSendContext) -> TelegramSendContext:
        return telegram_send_pipeline.build_send_chunks(ctx)

    async def resolve_send_image(self, ctx: TelegramSendContext) -> TelegramSendContext:
        return await telegram_send_pipeline.resolve_send_image(ctx)

    async def try_primary_send(self, ctx: TelegramSendContext) -> bool:
        return await telegram_send_pipeline.try_primary_send(self, ctx)

    async def try_degraded_send(self, ctx: TelegramSendContext) -> None:
        await telegram_send_pipeline.try_degraded_send(self, ctx)

    def finalize_send_metrics(self, ctx: TelegramSendContext) -> None:
        telegram_send_pipeline.finalize_send_metrics(ctx)

    async def send(self, content: NotificationContent) -> None:
        ctx = self.normalize_send_input(content)
        if ctx is None:
            return
        ctx = self.build_send_chunks(ctx)
        resolved_ctx = self.resolve_send_image(ctx)
        ctx = await resolved_ctx if inspect.isawaitable(resolved_ctx) else resolved_ctx
        try:
            sent = await self.try_primary_send(ctx)
            if not sent:
                await self.try_degraded_send(ctx)
        except (Exception, asyncio.CancelledError) as exc:
            _label_unsent_remainder(exc, content)
            raise
        self.finalize_send_metrics(ctx)


def _label_unsent_remainder(exc: BaseException, content: NotificationContent) -> None:
    """部分送达时给剩下的部分带上原通知的标题：配置页死信列表照样显示是哪条通知。

    不带 media_type：补发剩下的部分时不能再被合并通知攒进别的组。
    """
    remainder = unsent_remainder(exc)
    if remainder is None:
        return
    for field in ("display_title", "series_name"):
        value = getattr(content, field, None)
        if value:
            remainder[field] = value
