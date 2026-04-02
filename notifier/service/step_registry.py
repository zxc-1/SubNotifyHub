from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Optional

from core.exceptions.base import ValidationError
from core.logging import get_biz_logger

"""Pipeline step registry.

This module provides:
- :class:`StepRegistry` for injection (tests/plugins/embedders).
- A module-level *default_registry* used by the built-in pipeline.

Backward compatible helper functions remain:
    register(name)(fn)
    get(name)
    list_registered()
    is_registered(name)

The registry stores callables only; StepRunner deals with wrapping/metrics.
"""


biz = get_biz_logger(__name__)

StepFn = Callable[[Any], Awaitable[Any]]


class StepRegistry:
    def __init__(self) -> None:
        self._steps: Dict[str, StepFn] = {}

    def register(self, name: str) -> Callable[[StepFn], StepFn]:
        key = str(name or "").strip().lower()
        if not key:
            raise ValidationError("step name is empty")

        def _wrap(fn: StepFn) -> StepFn:
            prev = self._steps.get(key)
            if prev and prev is not fn:
                biz.warn(
                    "⚠️ 步骤注册冲突：检测到同名步骤重复注册，后者将覆盖前者。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议检查是否重复 import/重复装饰器注册。",
                    步骤=key,
                    旧函数=str(prev),
                    新函数=str(fn),
                )
            self._steps[key] = fn
            return fn

        return _wrap

    def get(self, name: str) -> Optional[StepFn]:
        key = str(name or "").strip().lower()
        if not key:
            return None
        return self._steps.get(key)

    def list_registered(self) -> list[str]:
        return sorted(self._steps.keys())

    def is_registered(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        return bool(key and key in self._steps)


default_registry = StepRegistry()


# -----------------------------------------------------------------------------
# Backward-compatible module-level helpers
# -----------------------------------------------------------------------------


def register(name: str) -> Callable[[StepFn], StepFn]:
    return default_registry.register(name)


def get(name: str) -> Optional[StepFn]:
    return default_registry.get(name)


def list_registered() -> list[str]:
    return default_registry.list_registered()


def is_registered(name: str) -> bool:
    return default_registry.is_registered(name)
