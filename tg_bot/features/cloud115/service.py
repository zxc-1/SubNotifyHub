"""115-related flows used by tg_bot.

This package is intentionally split by responsibility:
- login: QR login / cookie retrieval
- persistence: cookie/dir persistence
- offline_submit: dedup + submit + receipt composition
- dir_browser/offdir_picker: UI directory pickers
- queue: queue overview

This module remains the **compat facade**:
- existing imports like `from tg_bot.features.cloud115 import service as core` keep working
- shared constants, callback prefixes, and low-level dependencies are re-exported
"""

from __future__ import annotations

from core.logging import get_biz_logger, log_ok, log_run
from integrations.cloud115.client import Cloud115Client
from integrations.cloud115.qrcode import (
    QR_SESSIONS,
    exchange_qrcode_for_cookie,
    poll_qrcode_status,
)
from integrations.cloud115.qrcode import (
    start_qrcode_login as _start_qrcode_login,
)
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message,
    tg_edit_message_clear_kb,
    tg_edit_message_kb,
    tg_send_message,
    tg_send_message_ret,
    tg_send_photo_ret,
)
from settings.runtime import reload_settings
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.menu import _send_lixian_menu
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.patterns import ED2K_RE, MAGNET_RE, SHARE_RE, URL_RE
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.storage import (
    cleanup_pending_offline_dup,
    create_pending_offline_dup,
    delete_pending_offline_dup,
    get_pending_offline_dup,
    init_db,
    offline_dedup_filter_new,
    offline_dedup_purge,
    offline_seen_bump,
)

from .extract import (
    _extract_task_hint_from_resp,
    _magnet_min_url,
    _offline_key,
    _offline_title_and_brief,
)
from .login import start_qrcode_login
from .offline_submit import _extract_title_from_resp, handle_cloud115_offline
from .persistence import (
    _cloud115_resolve_wp_path_id,
    _current_dir_label,
    _persist_cloud115_cookie,
    _persist_cloud115_dir,
    _persist_env_local,
    _pick_dir_wp_path_id,
    persist_cloud115_cookie_async,
    persist_cloud115_dir_async,
)
from .templates import (
    _COPY_CB_PREFIX,
    _copy_link_kb,
    _render_magnet_receipt_card,
)

logger = get_biz_logger(__name__)


# -----------------------------------------------------------------------------
# Callback prefixes + session scopes (stable routing surface)
# -----------------------------------------------------------------------------


# callback prefixes
_QR_CB_PREFIX = CBPrefix.C115_QR
QR_CB_PREFIX = _QR_CB_PREFIX  # public alias
_QRSEL_CB_PREFIX = CBPrefix.C115_QRSEL
QRSEL_CB_PREFIX = _QRSEL_CB_PREFIX  # public alias
_DIR_CB_PREFIX = CBPrefix.C115_DIR
DIR_CB_PREFIX = _DIR_CB_PREFIX  # public alias
_OFFDIR_CB_PREFIX = CBPrefix.C115_OFFDIR
OFFDIR_CB_PREFIX = _OFFDIR_CB_PREFIX  # public alias
_DUP_CB_PREFIX = CBPrefix.C115_DUP
DUP_CB_PREFIX = _DUP_CB_PREFIX  # public alias

# Session scopes (unified in SessionManager)
_QR_META_SCOPE = "115qrmeta"
_QRSEL_META_SCOPE = "115qrsmeta"
_DIR_SCOPE = "115dir"
_OFFDIR_SCOPE = "115offdir"

# TTLs (seconds)
_QR_META_TTL_SEC = 20 * 60
_QRSEL_META_TTL_SEC = 10 * 60
_DIR_SESSION_TTL_SEC = 10 * 60
_OFFDIR_SESSION_TTL_SEC = 10 * 60


# -----------------------------------------------------------------------------
# Offline extraction + receipt helpers (re-export)
# -----------------------------------------------------------------------------


# Public alias (avoid underscore name outside this module)
COPY_CB_PREFIX = _COPY_CB_PREFIX


# -----------------------------------------------------------------------------
# Split modules (public entrypoints)
# -----------------------------------------------------------------------------


# -----------------------------------------------------------------------------
# Public exports
# -----------------------------------------------------------------------------

__all__ = [
    # Callback prefixes (stable routing surface)
    "QR_CB_PREFIX",
    "QRSEL_CB_PREFIX",
    "DIR_CB_PREFIX",
    "OFFDIR_CB_PREFIX",
    "DUP_CB_PREFIX",
    "COPY_CB_PREFIX",
    # Shared constants used by callback handlers
    "_QR_CB_PREFIX",
    "_QRSEL_CB_PREFIX",
    "_DIR_CB_PREFIX",
    "_OFFDIR_CB_PREFIX",
    "_DUP_CB_PREFIX",
    "_COPY_CB_PREFIX",
    "_QR_META_SCOPE",
    "_QRSEL_META_SCOPE",
    "_DIR_SCOPE",
    "_OFFDIR_SCOPE",
    "_QR_META_TTL_SEC",
    "_QRSEL_META_TTL_SEC",
    "_DIR_SESSION_TTL_SEC",
    "_OFFDIR_SESSION_TTL_SEC",
    # Core entrypoints
    "start_qrcode_login",
    "persist_cloud115_cookie_async",
    "persist_cloud115_dir_async",
    "handle_cloud115_offline",
    # Persistence helpers (compat)
    "_persist_env_local",
    "_persist_cloud115_cookie",
    "_persist_cloud115_dir",
    "_pick_dir_wp_path_id",
    "_current_dir_label",
    "_cloud115_resolve_wp_path_id",
    # Response parsing helpers (used by callbacks)
    "_extract_title_from_resp",
    # Dependencies re-exported for legacy modules
    "Cloud115Client",
    "get_settings",
    "reload_settings",
    "QR_SESSIONS",
    "exchange_qrcode_for_cookie",
    "poll_qrcode_status",
    "_start_qrcode_login",
    "log_ok",
    "log_run",
    "logger",
    "SESSION_MANAGER",
    # Telegram API helpers (legacy)
    "tg_answer_callback",
    "tg_edit_message",
    "tg_edit_message_clear_kb",
    "tg_edit_message_kb",
    "tg_clear_keyboard",
    "tg_send_message",
    "tg_send_message_ret",
    "tg_send_photo_ret",
    # Persistence/DB helpers used by callbacks
    "init_db",
    "offline_dedup_filter_new",
    "offline_dedup_purge",
    "offline_seen_bump",
    "cleanup_pending_offline_dup",
    "create_pending_offline_dup",
    "get_pending_offline_dup",
    "delete_pending_offline_dup",
    # Misc helpers used by legacy modules
    "_send_lixian_menu",
    "ED2K_RE",
    "MAGNET_RE",
    "SHARE_RE",
    "URL_RE",
    "TgOutMessage",
    # Exported extract/template helpers relied on by other feature modules
    "_offline_title_and_brief",
    "_magnet_min_url",
    "_extract_task_hint_from_resp",
    "_offline_key",
    "_copy_link_kb",
    "_render_magnet_receipt_card",
]
