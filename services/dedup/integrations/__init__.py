"""外部集成层

包含与外部系统（115网盘、Emby等）的集成代码。
"""

from .cloud115_ops import (
    Cloud115FileOps,
    get_cloud115_ops,
)

__all__ = [
    "Cloud115FileOps",
    "get_cloud115_ops",
]
