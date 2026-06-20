from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from core.exceptions.base import ValidationError
from core.logging import get_biz_logger
from domain.events import SourceEvent

"""Source parser registry (P2).

A source parser turns *raw inbound payloads* (usually dicts from an HTTP webhook)
into a typed :class:`domain.events.SourceEvent` envelope.

This isolates source-specific schema quirks and keeps the rest of the pipeline
working on a stable contract.
"""


biz = get_biz_logger(__name__)

ParserFn = Callable[[Any], SourceEvent]


class ParserRegistry:
    def __init__(self) -> None:
        self._parsers: Dict[str, ParserFn] = {}

    def register(self, source: str) -> Callable[[ParserFn], ParserFn]:
        key = str(source or "").strip().lower()
        if not key:
            raise ValidationError("source name is empty")

        def _wrap(fn: ParserFn) -> ParserFn:
            prev = self._parsers.get(key)
            if prev and prev is not fn:
                biz.warn(
                    "⚠️ 源解析器被覆盖：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    源=key,
                    旧解析器=str(prev),
                    新解析器=str(fn),
                )
            self._parsers[key] = fn
            return fn

        return _wrap

    def get(self, source: str) -> Optional[ParserFn]:
        key = str(source or "").strip().lower()
        if not key:
            return None
        return self._parsers.get(key)

    def unregister(self, source: str, expected: ParserFn | None = None) -> bool:
        key = str(source or "").strip().lower()
        if not key:
            return False
        current = self._parsers.get(key)
        if current is None:
            return False
        if expected is not None and current is not expected:
            return False
        self._parsers.pop(key, None)
        return True

    def list_registered(self) -> list[str]:
        return sorted(self._parsers.keys())

    def is_registered(self, source: str) -> bool:
        key = str(source or "").strip().lower()
        return bool(key and key in self._parsers)

    def parse(self, payload: Any, *, source: str) -> SourceEvent:
        """Parse payload into SourceEvent.

        - If a parser is registered for the source, it is used.
        - Otherwise, falls back to :meth:`SourceEvent.from_payload` for dict payloads.
        """
        key = str(source or "").strip().lower() or "unknown"
        fn = self.get(key)
        if fn is not None:
            return fn(payload)
        # Best-effort fallback for dict-like payloads.
        if isinstance(payload, SourceEvent):
            return payload
        if isinstance(payload, dict):
            return SourceEvent.from_payload(payload, source=key)
        raise ValidationError(f"unsupported payload type for source '{key}': {type(payload)!r}")


default_registry = ParserRegistry()


# Backward-compatible module-level helpers


def register(source: str) -> Callable[[ParserFn], ParserFn]:
    return default_registry.register(source)


def get(source: str) -> Optional[ParserFn]:
    return default_registry.get(source)


def list_registered() -> list[str]:
    return default_registry.list_registered()


def is_registered(source: str) -> bool:
    return default_registry.is_registered(source)


def unregister(source: str, expected: ParserFn | None = None) -> bool:
    return default_registry.unregister(source, expected=expected)
