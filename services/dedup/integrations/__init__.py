"""外部集成层

包含与外部系统（115网盘、Emby等）的集成代码。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from typing import Any as _Any

if TYPE_CHECKING:
    Cloud115FileOps: _Any
    get_cloud115_ops: _Any

__all__ = [
    "Cloud115FileOps",
    "get_cloud115_ops",
]


def _cloud115_ops_module():
    return import_module(".cloud115_ops", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_cloud115_ops_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
