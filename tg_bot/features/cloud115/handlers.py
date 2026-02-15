"""Cloud115 Telegram-bot feature: handler entrypoints.

This module is the *handlers* layer in the feature layout:
- handlers: entrypoints invoked from dispatcher/commands
- callbacks: callback_data processors
- service: orchestration/business rules
- views: UI composition helpers

For now, we keep behavior identical by re-exporting the existing canonical functions.
"""

from __future__ import annotations

from .commands import (
    _handle_cmd_dir as handle_cmd_dir,
)
from .commands import (
    _handle_cmd_queue as handle_cmd_queue,
)
from .service import (
    handle_cloud115_offline,
    persist_cloud115_cookie_async,
    persist_cloud115_dir_async,
    start_qrcode_login,
)

__all__ = [
    "handle_cloud115_offline",
    "start_qrcode_login",
    "persist_cloud115_cookie_async",
    "persist_cloud115_dir_async",
    "handle_cmd_dir",
    "handle_cmd_queue",
]
