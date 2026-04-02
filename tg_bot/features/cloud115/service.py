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

from importlib import import_module
from typing import Any

from core.logging import get_biz_logger
from integrations.cloud115.runtime_config import configure_cloud115_runtime
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import URLCategory, get_url

logger = get_biz_logger(__name__)

_cloud115_retry = get_retry_config(RetryCategory.EXTERNAL_SERVICE)
configure_cloud115_runtime(
    qrcode_base_url=get_url(URLCategory.CLOUD115_QRCODE),
    passport_base_url=get_url(URLCategory.CLOUD115_PASSPORT),
    referer_url=get_url(URLCategory.CLOUD115_REFERER),
    cloud115_timeout_s=get_timeout(TimeoutCategory.CLOUD115_API),
    http_default_timeout_s=get_timeout(TimeoutCategory.HTTP_DEFAULT),
    retry_max_attempts=_cloud115_retry.max_retries,
    retry_backoff=_cloud115_retry.backoff,
)


# -----------------------------------------------------------------------------
# Callback prefixes + session scopes (stable routing surface)
# -----------------------------------------------------------------------------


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


_PREFIX_EXPORTS = {
    "_QR_CB_PREFIX": "C115_QR",
    "QR_CB_PREFIX": "C115_QR",
    "_QRSEL_CB_PREFIX": "C115_QRSEL",
    "QRSEL_CB_PREFIX": "C115_QRSEL",
    "_DIR_CB_PREFIX": "C115_DIR",
    "DIR_CB_PREFIX": "C115_DIR",
    "_OFFDIR_CB_PREFIX": "C115_OFFDIR",
    "OFFDIR_CB_PREFIX": "C115_OFFDIR",
    "_DUP_CB_PREFIX": "C115_DUP",
    "DUP_CB_PREFIX": "C115_DUP",
    "_COPY_CB_PREFIX": "C115_COPY",
    "COPY_CB_PREFIX": "C115_COPY",
}

_EXPORT_MAP = {
    "CBPrefix": ("tg_bot.callbacks.prefixes", "CBPrefix"),
    "start_qrcode_login": (".login", "start_qrcode_login"),
    "persist_cloud115_cookie_async": (".persistence", "persist_cloud115_cookie_async"),
    "persist_cloud115_dir_async": (".persistence", "persist_cloud115_dir_async"),
    "handle_cloud115_offline": (".offline_submit_usecase", "handle_cloud115_offline"),
    "_persist_env_local": (".persistence", "_persist_env_local"),
    "_persist_cloud115_cookie": (".persistence", "_persist_cloud115_cookie"),
    "_persist_cloud115_dir": (".persistence", "_persist_cloud115_dir"),
    "_pick_dir_wp_path_id": (".persistence", "_pick_dir_wp_path_id"),
    "_current_dir_label": (".persistence", "_current_dir_label"),
    "_cloud115_resolve_wp_path_id": (".persistence", "_cloud115_resolve_wp_path_id"),
    "_extract_title_from_resp": (".offline_submit_resp", "extract_title_from_resp"),
    "Cloud115Client": ("integrations.cloud115.client", "Cloud115Client"),
    "get_settings": ("ports.settings_provider", "get_settings"),
    "reload_settings": ("settings.runtime", "reload_settings"),
    "QR_SESSIONS": ("integrations.cloud115.qrcode", "QR_SESSIONS"),
    "exchange_qrcode_for_cookie": (".login", "exchange_qrcode_for_cookie"),
    "poll_qrcode_status": (".login", "poll_qrcode_status"),
    "_start_qrcode_login": (".login", "start_qrcode_login"),
    "log_ok": ("core.logging", "log_ok"),
    "log_run": ("core.logging", "log_run"),
    "SESSION_MANAGER": ("tg_bot.common.session_manager", "SESSION_MANAGER"),
    "tg_answer_callback": ("ports.tg_bot_api", "tg_answer_callback"),
    "tg_edit_message": ("ports.tg_bot_api", "tg_edit_message"),
    "tg_edit_message_caption_kb": ("ports.tg_bot_api", "tg_edit_message_caption_kb"),
    "tg_edit_message_caption_clear_kb": ("ports.tg_bot_api", "tg_edit_message_caption_clear_kb"),
    "tg_edit_message_clear_kb": ("ports.tg_bot_api", "tg_edit_message_clear_kb"),
    "tg_edit_message_kb": ("ports.tg_bot_api", "tg_edit_message_kb"),
    "tg_clear_keyboard": ("ports.tg_bot_api", "tg_clear_keyboard"),
    "tg_send_message": ("ports.tg_bot_api", "tg_send_message"),
    "tg_send_message_ret": ("ports.tg_bot_api", "tg_send_message_ret"),
    "tg_send_photo_ret": ("ports.tg_bot_api", "tg_send_photo_ret"),
    "init_db": ("tg_bot.storage.schema", "init_db"),
    "offline_dedup_filter_new": ("tg_bot.storage.tables.offline", "offline_dedup_filter_new"),
    "offline_dedup_purge": ("tg_bot.storage.tables.offline", "offline_dedup_purge"),
    "offline_seen_bump": ("tg_bot.storage.tables.offline", "offline_seen_bump"),
    "cleanup_pending_offline_dup": ("tg_bot.storage.tables.offline", "cleanup_pending_offline_dup"),
    "create_pending_offline_dup": ("tg_bot.storage.tables.offline", "create_pending_offline_dup"),
    "get_pending_offline_dup": ("tg_bot.storage.tables.offline", "get_pending_offline_dup"),
    "delete_pending_offline_dup": ("tg_bot.storage.tables.offline", "delete_pending_offline_dup"),
    "_send_lixian_menu": ("tg_bot.common.menu", "_send_lixian_menu"),
    "ED2K_RE": ("tg_bot.common.patterns", "ED2K_RE"),
    "MAGNET_RE": ("tg_bot.common.patterns", "MAGNET_RE"),
    "SHARE_RE": ("tg_bot.common.patterns", "SHARE_RE"),
    "URL_RE": ("tg_bot.common.patterns", "URL_RE"),
    "TgOutMessage": ("tg_bot.common.outmsg", "TgOutMessage"),
    "_offline_title_and_brief": (".extract", "_offline_title_and_brief"),
    "_magnet_min_url": (".extract", "_magnet_min_url"),
    "_extract_task_hint_from_resp": (".extract", "_extract_task_hint_from_resp"),
    "_offline_key": (".extract", "_offline_key"),
    "_copy_link_kb": (".templates", "_copy_link_kb"),
    "_render_magnet_receipt_card": (".templates", "_render_magnet_receipt_card"),
}

_EXTRA_EXPORTS = {"CBPrefix"}

QR_CB_PREFIX: str
QRSEL_CB_PREFIX: str
DIR_CB_PREFIX: str
OFFDIR_CB_PREFIX: str
DUP_CB_PREFIX: str
COPY_CB_PREFIX: str
_QR_CB_PREFIX: str
_QRSEL_CB_PREFIX: str
_DIR_CB_PREFIX: str
_OFFDIR_CB_PREFIX: str
_DUP_CB_PREFIX: str
_COPY_CB_PREFIX: str
start_qrcode_login: Any
persist_cloud115_cookie_async: Any
persist_cloud115_dir_async: Any
handle_cloud115_offline: Any
_persist_env_local: Any
_persist_cloud115_cookie: Any
_persist_cloud115_dir: Any
_pick_dir_wp_path_id: Any
_current_dir_label: Any
_cloud115_resolve_wp_path_id: Any
_extract_title_from_resp: Any
Cloud115Client: Any
get_settings: Any
reload_settings: Any
QR_SESSIONS: Any
exchange_qrcode_for_cookie: Any
poll_qrcode_status: Any
_start_qrcode_login: Any
log_ok: Any
log_run: Any
SESSION_MANAGER: Any
tg_answer_callback: Any
tg_edit_message: Any
tg_edit_message_caption_kb: Any
tg_edit_message_caption_clear_kb: Any
tg_edit_message_clear_kb: Any
tg_edit_message_kb: Any
tg_clear_keyboard: Any
tg_send_message: Any
tg_send_message_ret: Any
tg_send_photo_ret: Any
init_db: Any
offline_dedup_filter_new: Any
offline_dedup_purge: Any
offline_seen_bump: Any
cleanup_pending_offline_dup: Any
create_pending_offline_dup: Any
get_pending_offline_dup: Any
delete_pending_offline_dup: Any
_send_lixian_menu: Any
ED2K_RE: Any
MAGNET_RE: Any
SHARE_RE: Any
URL_RE: Any
TgOutMessage: Any
_offline_title_and_brief: Any
_magnet_min_url: Any
_extract_task_hint_from_resp: Any
_offline_key: Any
_copy_link_kb: Any
_render_magnet_receipt_card: Any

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
    "tg_edit_message_caption_kb",
    "tg_edit_message_caption_clear_kb",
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


def _module_for(module_name: str):
    return import_module(module_name, __package__)


def _exported_attr(name: str):
    module_name, attr_name = _EXPORT_MAP[name]
    return getattr(_module_for(module_name), attr_name)


def _cb_prefix(prefix_name: str):
    return getattr(_exported_attr("CBPrefix"), prefix_name)


def __getattr__(name: str):
    if name in _PREFIX_EXPORTS:
        return _cb_prefix(_PREFIX_EXPORTS[name])
    if name in _EXPORT_MAP:
        return _exported_attr(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__) | _EXTRA_EXPORTS)
