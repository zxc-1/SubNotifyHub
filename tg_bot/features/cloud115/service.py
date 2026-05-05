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

from typing import Any, SupportsIndex

from core.logging import get_biz_logger, log_ok, log_run
from integrations.cloud115.client import Cloud115Client
from integrations.cloud115.qrcode import QR_SESSIONS
from integrations.cloud115.runtime_config import configure_cloud115_runtime
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message,
    tg_edit_message_caption_clear_kb,
    tg_edit_message_caption_kb,
    tg_edit_message_clear_kb,
    tg_edit_message_kb,
    tg_send_message,
    tg_send_message_ret,
    tg_send_photo_ret,
)
from settings.retries import RetryCategory, get_retry_config
from settings.runtime import reload_settings
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import URLCategory, get_url
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.menu import _send_lixian_menu
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.patterns import ED2K_RE, MAGNET_RE, SHARE_RE, URL_RE
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.features.cloud115.extract import (
    _extract_task_hint_from_resp,
    _magnet_min_url,
    _offline_key,
    _offline_title_and_brief,
)
from tg_bot.features.cloud115.login import (
    exchange_qrcode_for_cookie,
    poll_qrcode_status,
    start_qrcode_login,
)
from tg_bot.features.cloud115.offline_submit_resp import extract_title_from_resp as _extract_title_from_resp
from tg_bot.features.cloud115.offline_submit_usecase import handle_cloud115_offline
from tg_bot.features.cloud115.persistence import (
    _cloud115_resolve_wp_path_id,
    _current_dir_label,
    _persist_cloud115_cookie,
    _persist_cloud115_dir,
    _persist_env_local,
    _pick_dir_wp_path_id,
    persist_cloud115_cookie_async,
    persist_cloud115_dir_async,
)
from tg_bot.features.cloud115.templates import _copy_link_kb, _render_magnet_receipt_card
from tg_bot.storage.schema import init_db
from tg_bot.storage.tables.offline import (
    cleanup_pending_offline_dup,
    create_pending_offline_dup,
    delete_pending_offline_dup,
    get_pending_offline_dup,
    offline_dedup_filter_new,
    offline_dedup_purge,
    offline_seen_bump,
)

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


class _LiveCBPrefix(str):
    _prefix_name: str

    def __new__(cls, name: str) -> "_LiveCBPrefix":
        value = getattr(CBPrefix, name)
        instance = str.__new__(cls, str(value))
        instance._prefix_name = name
        return instance

    def _raw(self) -> object:
        from tg_bot.callbacks.prefixes import CBPrefix as _RuntimeCBPrefix

        return getattr(_RuntimeCBPrefix, self._prefix_name)

    def _value(self) -> str:
        return str(self._raw())

    def __getattribute__(self, name: str):
        if name.startswith("_"):
            return super().__getattribute__(name)
        value = super().__getattribute__("_value")()
        attr = getattr(value, name, None)
        if attr is not None:
            return attr
        return super().__getattribute__(name)

    def __str__(self) -> str:
        return self._value()

    def __repr__(self) -> str:
        return repr(self._value())

    def __format__(self, spec: str) -> str:
        return format(self._value(), spec)

    def __eq__(self, other: object) -> bool:
        return self._raw() is other or self._value() == str(other)

    def __hash__(self) -> int:
        return hash(self._value())

    def __len__(self) -> int:
        return len(self._value())

    def __iter__(self):
        return iter(self._value())

    def __getitem__(self, key):
        return self._value()[key]

    def __contains__(self, item: object) -> bool:
        return str(item) in self._value()

    def __bool__(self) -> bool:
        return bool(self._value())

    def __add__(self, other: object) -> str:
        return self._value() + str(other)

    def __radd__(self, other: object) -> str:
        return str(other) + self._value()

    def __mul__(self, count: SupportsIndex) -> str:
        return self._value() * count

    def __rmul__(self, count: SupportsIndex) -> str:
        return self._value() * count

    def __lt__(self, other: object) -> bool:
        return self._value() < str(other)

    def __le__(self, other: object) -> bool:
        return self._value() <= str(other)

    def __gt__(self, other: object) -> bool:
        return self._value() > str(other)

    def __ge__(self, other: object) -> bool:
        return self._value() >= str(other)


# -----------------------------------------------------------------------------
# Offline extraction + receipt helpers (re-export)
# -----------------------------------------------------------------------------


_QR_CB_PREFIX = _LiveCBPrefix("C115_QR")
QR_CB_PREFIX = _QR_CB_PREFIX
_QRSEL_CB_PREFIX = _LiveCBPrefix("C115_QRSEL")
QRSEL_CB_PREFIX = _QRSEL_CB_PREFIX
_DIR_CB_PREFIX = _LiveCBPrefix("C115_DIR")
DIR_CB_PREFIX = _DIR_CB_PREFIX
_OFFDIR_CB_PREFIX = _LiveCBPrefix("C115_OFFDIR")
OFFDIR_CB_PREFIX = _OFFDIR_CB_PREFIX
_DUP_CB_PREFIX = _LiveCBPrefix("C115_DUP")
DUP_CB_PREFIX = _DUP_CB_PREFIX
_COPY_CB_PREFIX = _LiveCBPrefix("C115_COPY")
COPY_CB_PREFIX = _COPY_CB_PREFIX
_start_qrcode_login = start_qrcode_login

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


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__) | {"CBPrefix"})
