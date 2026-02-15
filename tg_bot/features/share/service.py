"""Share feature public API.

This module is a thin **compatibility facade** for the share-link flows.

Historically, the share-link implementation lived in a single huge module.
It has since been split into smaller modules under ``tg_bot.features.share`` and
other packages. External callers (and older code) still import symbols from this
module, so we re-export them here to keep imports stable.
"""

from __future__ import annotations

from core.logging import get_biz_logger
from domain.share115.url import parse_share_url
from domain.tmdb_match.fingerprint import make_series_fingerprints, make_title_fingerprint

# ---- forward bridge / subscriptions -----------------------------------------
from forward_bridge.auth import have_token
from forward_bridge.subscriptions import build_subscribe_payload
from forward_bridge.subscriptions_tasks import create_mediahelp_sub_task

# ---- integrations ------------------------------------------------------------
from integrations.share115.share115_client import Share115Client
from integrations.share115.share115_resolve import resolve_best_video_for_share
from integrations.tmdb_match.client import fetch_tmdb_detail

# ---- tg api re-exports (used by callbacks) -----------------------------------
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_edit_message_kb,
    tg_send_message,
    tg_send_message_ret,
)
from tg_bot.common.outmsg import TgOutMessage

# ---- stable public constants -------------------------------------------------
from tg_bot.common.pick_ui import CB_PREFIX  # callback prefix for picker UI
from tg_bot.common.pick_ui import build_pick_keyboard as _build_pick_keyboard
from tg_bot.common.pick_ui import format_candidate_line as _format_candidate_line

# ---- persistence / db --------------------------------------------------------
from tg_bot.storage.schema import init_db
from tg_bot.storage.tables.pending_choice import delete_pending_choice, get_pending_choice
from tg_bot.storage.tables.share_map import (
    delete_mapping,
    get_mapping,
    upsert_mapping,
)
from tg_bot.storage.tables.title_series import (
    upsert_series_mapping,
    upsert_title_mapping,
)

from .share_format import _to_int
from .share_signatures import compute_share_file_sig_v2 as compute_share_file_sig

# ---- local helpers -----------------------------------------------------------
from .share_usecase import handle_share_link

biz = get_biz_logger(__name__)

__all__ = [
    "CB_PREFIX",
    "Share115Client",
    "_to_int",
    "build_subscribe_payload",
    "compute_share_file_sig",
    "create_mediahelp_sub_task",
    "delete_mapping",
    "delete_pending_choice",
    "fetch_tmdb_detail",
    "get_mapping",
    "get_pending_choice",
    "get_settings",
    "handle_share_link",
    "have_token",
    "init_db",
    "make_series_fingerprints",
    "make_title_fingerprint",
    "parse_share_url",
    "resolve_best_video_for_share",
    "tg_answer_callback",
    "tg_clear_keyboard",
    "tg_edit_message_kb",
    "tg_send_message",
    "tg_send_message_ret",
    "upsert_mapping",
    "upsert_series_mapping",
    "upsert_title_mapping",
    "TgOutMessage",
    "_build_pick_keyboard",
    "_format_candidate_line",
    "biz",
]
