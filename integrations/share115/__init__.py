"""115 share integration.

Stable public imports (preferred):

- `from integrations.share115 import Share115Client`
- `from integrations.share115 import parse_share_url, build_share_url, pick_share_host_from_url, normalize_share_host`
- `from integrations.share115 import resolve_best_video_for_share`

Implementation is split into:
- `share115_url.py` (URL parsing/building)
- `share115_client.py` (HTTP transport)
- `share115_resolve.py` (BFS scanning/resolution)

A legacy `core.py` remains as a compatibility import path.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import share115_client as _share115_client
    from . import share115_resolve as _share115_resolve
    from . import share115_url as _share115_url

    Share115Client = _share115_client.Share115Client
    parse_share_url = _share115_url.parse_share_url
    build_share_url = _share115_url.build_share_url
    pick_share_host_from_url = _share115_url.pick_share_host_from_url
    normalize_share_host = _share115_url.normalize_share_host
    resolve_best_video_for_share = _share115_resolve.resolve_best_video_for_share

__all__ = [
    "Share115Client",
    "parse_share_url",
    "build_share_url",
    "pick_share_host_from_url",
    "normalize_share_host",
    "resolve_best_video_for_share",
]

_EXPORT_MAP = {
    "Share115Client": ".share115_client",
    "parse_share_url": ".share115_url",
    "build_share_url": ".share115_url",
    "pick_share_host_from_url": ".share115_url",
    "normalize_share_host": ".share115_url",
    "resolve_best_video_for_share": ".share115_resolve",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
