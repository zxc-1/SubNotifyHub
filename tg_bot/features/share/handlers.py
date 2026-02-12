"""Share feature public handlers (compat facade).

Historically this module contained multiple entrypoints. The implementation has
been split; this file re-exports stable handler names.
"""

from .share_usecase import handle_share_link
from .resolve_no_tmdb import handle_share_without_tmdb
from .callbacks import handle_cmd_map, handle_cmd_unbind

__all__ = [
    "handle_cmd_map",
    "handle_cmd_unbind",
    "handle_share_link",
    "handle_share_without_tmdb",
]
