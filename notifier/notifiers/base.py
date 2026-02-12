from __future__ import annotations

from core.logging import get_biz_logger
from abc import ABC, abstractmethod

from ..models import NotificationContent
from .registry import register


class Notifier(ABC):
    @abstractmethod
    async def send(self, content: NotificationContent) -> None:
        ...


@register("dummy")
class DummyNotifier(Notifier):
    """DRY_RUN 用：不发送，只打印到日志/控制台"""

    async def send(self, content: NotificationContent) -> None:
        biz = get_biz_logger(__name__)
        biz.detail("🧪【演练模式】将发送通知（未实际发送）")
        biz.detail(content.text)
