"""Backward-compatible shim.

The service layer was split into notifier.service.* modules for maintainability.
"""

from notifier.service.process import process_emby_item

__all__ = ["process_emby_item"]
