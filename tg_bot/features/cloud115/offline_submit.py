from __future__ import annotations

"""Compat facade for Cloud115 offline submit.

The implementation was moved to :mod:`tg_bot.features.cloud115.offline_submit_usecase`
so this module stays small and stable.

Public surface:
- handle_cloud115_offline
- _extract_title_from_resp (used by duplicate-confirm callbacks)
"""

from .offline_submit_resp import extract_title_from_resp as _extract_title_from_resp
from .offline_submit_usecase import COPY_CB_PREFIX, handle_cloud115_offline

__all__ = [
    "handle_cloud115_offline",
    "_extract_title_from_resp",
    "COPY_CB_PREFIX",
]
