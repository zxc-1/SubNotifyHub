from __future__ import annotations

from typing import Callable, Dict, Optional

from core.exceptions.base import ValidationError
from core.logging import get_biz_logger
from domain.models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta

"""Template renderer registry (P2).

Goal
----
Make notification text rendering extensible without editing core code.

Historically :mod:`notifier.templates` exposed a single global ``renderer``
instance. That made it hard to:

- swap template styles via configuration
- let plugins provide additional templates
- test rendering in isolation

This registry stores *render functions*.

Plugins can register a renderer like:

.. code-block:: python

    from notifier.templates.registry import register

    @register("my_style")
    def render_notification(local, tmdb, mediainfo, is_adult, nfo=None) -> str:
        ...

The active renderer is selected by ``Settings.TEMPLATE_RENDERER``.
"""


biz = get_biz_logger(__name__)


RenderFn = Callable[[LocalMeta, Optional[TmdbMeta], Optional[MediaInfo], bool, Optional[NfoMeta]], str]


class TemplateRegistry:
    def __init__(self) -> None:
        self._renderers: Dict[str, RenderFn] = {}

    def register(self, name: str) -> Callable[[RenderFn], RenderFn]:
        key = str(name or "").strip().lower()
        if not key:
            raise ValidationError("template renderer name is empty")

        def _wrap(fn: RenderFn) -> RenderFn:
            prev = self._renderers.get(key)
            if prev and prev is not fn:
                biz.warn(
                    "⚠️ 模板渲染器被覆盖：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    渲染器名称=key,
                    原函数=str(prev),
                    新函数=str(fn),
                )
            self._renderers[key] = fn
            return fn

        return _wrap

    def get(self, name: str) -> Optional[RenderFn]:
        key = str(name or "").strip().lower()
        if not key:
            return None
        return self._renderers.get(key)

    def list_registered(self) -> list[str]:
        return sorted(self._renderers.keys())

    def is_registered(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        return bool(key and key in self._renderers)


default_registry = TemplateRegistry()


# -----------------------------------------------------------------------------
# Backward-compatible module-level helpers
# -----------------------------------------------------------------------------


def register(name: str) -> Callable[[RenderFn], RenderFn]:
    return default_registry.register(name)


def get(name: str) -> Optional[RenderFn]:
    return default_registry.get(name)


def list_registered() -> list[str]:
    return default_registry.list_registered()


def is_registered(name: str) -> bool:
    return default_registry.is_registered(name)
