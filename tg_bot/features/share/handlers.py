"""Share feature public handlers (compat facade).

Historically this module contained multiple entrypoints. The implementation has
been split; this file keeps stable handler names while avoiding import cycles.
"""

from __future__ import annotations

from typing import Any, List

from .resolve_no_tmdb import handle_share_without_tmdb
from .share_usecase import handle_share_link


async def handle_cmd_map(chat_id: int, args: List[str]) -> Any:
    # Lazy import to avoid circular dependency with callbacks/service.
    from .callbacks import handle_cmd_map as _impl

    return await _impl(chat_id, args)


async def handle_cmd_unbind(chat_id: int, args: List[str]) -> Any:
    from .callbacks import handle_cmd_unbind as _impl

    return await _impl(chat_id, args)


__all__ = [
    "handle_cmd_map",
    "handle_cmd_unbind",
    "handle_share_link",
    "handle_share_without_tmdb",
]
