"""115 share resolve compatibility facade.

Public entry remains in this module; helper implementation moved to
`share115_resolve_helpers.py` so `share115_select_flow` can stay on the
existing import path while the facade remains thin.
"""

from __future__ import annotations

from typing import Any

from ports.stores import get_kv_store_async as _get_kv_store_async

from . import share115_resolve_helpers

biz = share115_resolve_helpers.biz
RESOLVE_CACHE = share115_resolve_helpers.RESOLVE_CACHE
_RESOLVE_CACHE = share115_resolve_helpers._RESOLVE_CACHE

__all__ = ["resolve_best_video_for_share"]


def __getattr__(name: str) -> Any:
    return getattr(share115_resolve_helpers, name)


def get_kv_store_async():
    return _get_kv_store_async()


async def resolve_best_video_for_share(
    client,
    *,
    share_code: str,
    receive_code: str | None = None,
    max_depth: int = 3,
    max_dir_scans: int = 10,
):
    from . import share115_select_flow

    return await share115_select_flow.resolve_best_video_for_share(
        client,
        share_code=share_code,
        receive_code=receive_code,
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
    )
