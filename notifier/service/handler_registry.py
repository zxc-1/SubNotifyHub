"""Event handler registry (P2).

A handler converts a parsed :class:`domain.events.SourceEvent` into a
:class:`notifier.models.NotificationContent` (or None).

Routing key is (source, event). Event matching supports:
- exact match
- '*' wildcard (per-source)
- global '*' wildcard

Plugins can register extra handlers via ``app.state.plugin_registry.data``.
"""

from __future__ import annotations

from typing import Awaitable, Callable, Dict, Optional, Tuple

from core.logging import get_biz_logger
from domain.events import SourceEvent
from domain.models import NotificationContent

biz = get_biz_logger(__name__)

HandlerFn = Callable[[SourceEvent], Awaitable[Optional[NotificationContent]]]


class HandlerRegistry:
    def __init__(self) -> None:
        # (source,event) -> handler
        self._handlers: Dict[Tuple[str, str], HandlerFn] = {}

    def register(self, source: str, event: str = "*") -> Callable[[HandlerFn], HandlerFn]:
        s = str(source or "").strip().lower() or "*"
        e = str(event or "").strip().lower() or "*"

        def _wrap(fn: HandlerFn) -> HandlerFn:
            key = (s, e)
            prev = self._handlers.get(key)
            if prev and prev is not fn:
                biz.warn(
                    "⚠️ 处理器注册冲突：检测到同源同事件重复注册，后者将覆盖前者。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议检查是否重复 import/重复注册。",
                    源=s,
                    事件=e,
                    旧处理器=str(prev),
                    新处理器=str(fn),
                )
            self._handlers[key] = fn
            return fn

        return _wrap

    def get(self, source: str, event: str) -> Optional[HandlerFn]:
        s = str(source or "").strip().lower() or "*"
        e = str(event or "").strip().lower() or "*"
        # 1) exact
        fn = self._handlers.get((s, e))
        if fn:
            return fn
        # 2) per-source wildcard
        fn = self._handlers.get((s, "*"))
        if fn:
            return fn
        # 3) global wildcard
        return self._handlers.get(("*", "*"))

    def list_registered(self) -> list[str]:
        return [f"{s}:{e}" for (s, e) in sorted(self._handlers.keys())]


default_registry = HandlerRegistry()


def register(source: str, event: str = "*") -> Callable[[HandlerFn], HandlerFn]:
    return default_registry.register(source, event)
