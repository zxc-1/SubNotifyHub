"""115 cloud feature slice.

This package is the canonical import surface for Cloud115 Telegram-bot flows.

The dispatcher imports this module as a facade. Internal implementation lives in:
- tg_bot/features/cloud115/service.py
- tg_bot/features/cloud115/(qr_login, dir_browser, offdir_picker, etc)

Public behavior (prefixes, callback_data formats, command semantics) is preserved.
"""

# Core symbols (including historical underscore constants)
from .commands import (
    _handle_cmd_dir,
    _handle_cmd_queue,
)
from .copy_link import _process_115copy_callback
from .dedup import _process_115dup_callback
from .dir_browser import (
    _process_115dir_callback,
    _start_dir_browser,
)
from .extract import (
    _decode_wrapped_link,
    _extract_cloud115_offline_urls,
    extract_cloud115_offline_urls,
)
from .offdir_picker import (
    _process_115offdir_callback,
    start_offdir_picker,
)
from .qr_login import (
    _process_115qr_callback,
    _process_115qrsel_callback,
    handle_cloud115_qrcode_login,
)
from .service import (
    _COPY_CB_PREFIX,
    _DIR_CB_PREFIX,
    _DUP_CB_PREFIX,
    _OFFDIR_CB_PREFIX,
    _QR_CB_PREFIX,
    _QRSEL_CB_PREFIX,
    _persist_cloud115_cookie,
    _persist_cloud115_dir,
    handle_cloud115_offline,
)

# Public aliases (dispatcher should avoid leading-underscore names)
QR_CB_PREFIX = _QR_CB_PREFIX
QRSEL_CB_PREFIX = _QRSEL_CB_PREFIX
DIR_CB_PREFIX = _DIR_CB_PREFIX
OFFDIR_CB_PREFIX = _OFFDIR_CB_PREFIX
DUP_CB_PREFIX = _DUP_CB_PREFIX
COPY_CB_PREFIX = _COPY_CB_PREFIX

# QR login

process_115qr_callback = _process_115qr_callback
process_115qrsel_callback = _process_115qrsel_callback

# Directory browser

process_115dir_callback = _process_115dir_callback

# Per-submission directory picker

process_115offdir_callback = _process_115offdir_callback

# Offline helpers

process_115dup_callback = _process_115dup_callback
process_115copy_callback = _process_115copy_callback

# Small commands

handle_cmd_dir = _handle_cmd_dir
handle_cmd_queue = _handle_cmd_queue

__all__ = [
    # constants (public)
    "QR_CB_PREFIX",
    "QRSEL_CB_PREFIX",
    "DIR_CB_PREFIX",
    "OFFDIR_CB_PREFIX",
    "DUP_CB_PREFIX",
    "COPY_CB_PREFIX",
    # constants (legacy underscore)
    "_QR_CB_PREFIX",
    "_QRSEL_CB_PREFIX",
    "_DIR_CB_PREFIX",
    "_OFFDIR_CB_PREFIX",
    "_DUP_CB_PREFIX",
    "_COPY_CB_PREFIX",
    # helpers
    "_decode_wrapped_link",
    "_extract_cloud115_offline_urls",
    "extract_cloud115_offline_urls",
    "_persist_cloud115_cookie",
    "_persist_cloud115_dir",
    # main entrypoints
    "handle_cloud115_offline",
    "handle_cloud115_qrcode_login",
    "start_offdir_picker",
    # callbacks (public)
    "process_115qr_callback",
    "process_115qrsel_callback",
    "process_115dir_callback",
    "process_115offdir_callback",
    "process_115dup_callback",
    "process_115copy_callback",
    # callbacks (legacy underscore)
    "_process_115qr_callback",
    "_process_115qrsel_callback",
    "_process_115dir_callback",
    "_process_115offdir_callback",
    "_process_115dup_callback",
    "_process_115copy_callback",
    # commands (public)
    "handle_cmd_dir",
    "handle_cmd_queue",
    # commands (legacy underscore)
    "_handle_cmd_dir",
    "_handle_cmd_queue",
    # internal views
    "_start_dir_browser",
]


def register_callbacks(reg) -> None:
    """Register callback routes for Cloud115 slice."""
    reg.add_prefix(QRSEL_CB_PREFIX, process_115qrsel_callback, name="115_qrsel")
    reg.add_prefix(QR_CB_PREFIX, process_115qr_callback, name="115_qr")
    reg.add_prefix(DIR_CB_PREFIX, process_115dir_callback, name="115_dir")
    reg.add_prefix(OFFDIR_CB_PREFIX, process_115offdir_callback, name="115_offdir")
    reg.add_prefix(DUP_CB_PREFIX, process_115dup_callback, name="115_dup")
    reg.add_prefix(COPY_CB_PREFIX, process_115copy_callback, name="115_copy")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    from ports.tg_bot_api import tg_send_message

    async def _cmd_115login() -> None:
        if str(chat_type or "") != "private":
            await tg_send_message(chat_id, "⚠️ /115login 只能在私聊中使用（避免二维码泄露）")
            return
        await handle_cloud115_qrcode_login(chat_id, user_id)

    async def _cmd_dir() -> None:
        await handle_cmd_dir(chat_id, user_id)

    async def _cmd_queue() -> None:
        await handle_cmd_queue(chat_id)

    reg.add(["115login"], _cmd_115login)
    reg.add(["dir"], _cmd_dir)
    reg.add(["queue"], _cmd_queue)
