"""Cloud115 Telegram-bot feature: callback processors (inline keyboards)."""

from __future__ import annotations

from .copy_link import _process_115copy_callback
from .dedup import _process_115dup_callback
from .dir_browser import _process_115dir_callback
from .offdir_picker import _process_115offdir_callback
from .qr_login import _process_115qr_callback, _process_115qrsel_callback
from .service import (
    _COPY_CB_PREFIX,
    _DIR_CB_PREFIX,
    _DUP_CB_PREFIX,
    _OFFDIR_CB_PREFIX,
    _QR_CB_PREFIX,
    _QRSEL_CB_PREFIX,
)

__all__ = [
    "_QR_CB_PREFIX",
    "_QRSEL_CB_PREFIX",
    "_DIR_CB_PREFIX",
    "_OFFDIR_CB_PREFIX",
    "_DUP_CB_PREFIX",
    "_COPY_CB_PREFIX",
    "_process_115qr_callback",
    "_process_115qrsel_callback",
    "_process_115dir_callback",
    "_process_115offdir_callback",
    "_process_115dup_callback",
    "_process_115copy_callback",
]
