"""Event handler registry (P2).

Maps (source, event) -> handler.

- ``source`` is a normalized string (e.g. "emby").
- ``event`` is an optional normalized string; "*" is the wildcard.

Handlers accept a typed :class:`domain.events.SourceEvent` and return an
optional :class:`notifier.models.NotificationContent`.

This enables plugins to override or extend processing for certain events without
modifying the core pipeline.
"""

from __future__ import annotations

from typing import Awaitable, Callable, Dict, Optional, Tuple

from core.logging import get_biz_logger
from domain.events import SourceEvent
from domain.models import NotificationContent

biz = get_biz_logger(__name__)

HandlerFn = Callable[[SourceEvent], Awaitable[Optional[NotificationContent]]]


def _norm_source(source: str) -> str:
    return str(source or "").strip().lower() or "unknown"


def _norm_event(event: str | None) -> str:
    e = str(event or "").strip().lower()
    return e or "*"


class EventHandlerRegistry:
    def __init__(self) -> None:
        # (source,event) -> handler
        self._handlers: Dict[Tuple[str, str], HandlerFn] = {}

    def register(self, source: str, event: str | None = "*") -> Callable[[HandlerFn], HandlerFn]:
        s = _norm_source(source)
        e = _norm_event(event)

        def _wrap(fn: HandlerFn) -> HandlerFn:
            key = (s, e)
            prev = self._handlers.get(key)
            if prev and prev is not fn:
                biz.warn(
                    "⚠️ 事件处理器注册冲突：检测到同源同事件重复注册，后者将覆盖前者。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议检查是否重复 import/重复注册。",
                    源=s,
                    事件=e,
                    旧处理器=str(prev),
                    新处理器=str(fn),
                )
            self._handlers[key] = fn
            return fn

        return _wrap

    def get(self, source: str, event: str | None) -> Optional[HandlerFn]:
        s = _norm_source(source)
        # exact match first, then wildcard
        e = _norm_event(event)
        fn = self._handlers.get((s, e))
        if fn is not None:
            return fn
        fn = self._handlers.get((s, "*"))
        if fn is not None:
            return fn
        # final fallback: global wildcard
        return self._handlers.get(("*", "*"))

    def unregister(self, source: str, event: str | None = "*", expected: HandlerFn | None = None) -> bool:
        key = (_norm_source(source), _norm_event(event))
        current = self._handlers.get(key)
        if current is None:
            return False
        if expected is not None and current is not expected:
            return False
        self._handlers.pop(key, None)
        return True

    def list_registered(self) -> list[str]:
        return sorted([f"{s}:{e}" for (s, e) in self._handlers.keys()])


default_registry = EventHandlerRegistry()


def register(source: str, event: str | None = "*") -> Callable[[HandlerFn], HandlerFn]:
    return default_registry.register(source, event)


def get(source: str, event: str | None) -> Optional[HandlerFn]:
    return default_registry.get(source, event)


def list_registered() -> list[str]:
    return default_registry.list_registered()


def unregister(source: str, event: str | None = "*", expected: HandlerFn | None = None) -> bool:
    return default_registry.unregister(source, event, expected=expected)
