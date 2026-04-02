"""Share feature public API.

This module is a thin **compatibility facade** for the share-link flows.

Historically, the share-link implementation lived in a single huge module.
It has since been split into smaller modules under ``tg_bot.features.share`` and
other packages. External callers (and older code) still import symbols from this
module, so we re-export them here to keep imports stable.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING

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

biz = get_biz_logger(__name__)

if TYPE_CHECKING:
    CB_PREFIX = ""


def _pick_ui_module() -> ModuleType:
    return import_module("tg_bot.common.pick_ui")


def _share_signatures_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_signatures")


def _share_usecase_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_usecase")


def _cb_prefix() -> str:
    return str(_pick_ui_module().CB_PREFIX)


def _build_pick_keyboard(*args, **kwargs):
    return _pick_ui_module().build_pick_keyboard(*args, **kwargs)


def _format_candidate_line(*args, **kwargs):
    return _pick_ui_module().format_candidate_line(*args, **kwargs)


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"CB_PREFIX"})


def compute_share_file_sig(*args, **kwargs):
    return _share_signatures_module().compute_share_file_sig_v2(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    return await _share_usecase_module().handle_share_link(*args, **kwargs)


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
