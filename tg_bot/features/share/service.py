"""Share feature public API.

This module is a thin compatibility facade for share-link flows.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

from core.logging import get_biz_logger

from .share_format import _to_int

if TYPE_CHECKING:
    from domain.share115.url import parse_share_url
    from domain.tmdb_match.fingerprint import make_series_fingerprints, make_title_fingerprint
    from forward_bridge.auth import have_token
    from forward_bridge.subscriptions import build_subscribe_payload
    from forward_bridge.subscriptions_tasks import create_mediahelp_sub_task
    from integrations.share115.share115_client import Share115Client
    from integrations.share115.share115_resolve import resolve_best_video_for_share
    from integrations.tmdb_match.tmdb_match import fetch_tmdb_detail
    from ports.settings_provider import get_settings
    from ports.tg_bot_api import tg_answer_callback, tg_clear_keyboard, tg_edit_message_kb, tg_send_message, tg_send_message_ret
    from tg_bot.common.outmsg import TgOutMessage
    from tg_bot.common.pick_ui import CB_PREFIX
    from tg_bot.storage.schema import init_db
    from tg_bot.storage.tables.pending_choice import delete_pending_choice, get_pending_choice
    from tg_bot.storage.tables.share_map import delete_mapping, get_mapping, upsert_mapping
    from tg_bot.storage.tables.title_series import upsert_series_mapping, upsert_title_mapping

biz = get_biz_logger(__name__)
_LOCAL_EXPORTS = {"_to_int": _to_int}


def _pick_ui_module():
    return import_module("tg_bot.common.pick_ui")


def _share_signatures_module():
    return import_module("tg_bot.features.share.share_signatures")


def _share_usecase_module():
    return import_module("tg_bot.features.share.share_usecase")


def _share_ui_module():
    return import_module("tg_bot.features.share.share_ui")


def _share_format_module():
    return import_module("tg_bot.features.share.share_format")


_EXPORT_MAP = {
    "Share115Client": ("integrations.share115.share115_client", "Share115Client"),
    "build_subscribe_payload": ("forward_bridge.subscriptions", "build_subscribe_payload"),
    "create_mediahelp_sub_task": ("forward_bridge.subscriptions_tasks", "create_mediahelp_sub_task"),
    "delete_mapping": ("tg_bot.storage.tables.share_map", "delete_mapping"),
    "delete_pending_choice": ("tg_bot.storage.tables.pending_choice", "delete_pending_choice"),
    "fetch_tmdb_detail": ("integrations.tmdb_match.client", "fetch_tmdb_detail"),
    "get_mapping": ("tg_bot.storage.tables.share_map", "get_mapping"),
    "get_pending_choice": ("tg_bot.storage.tables.pending_choice", "get_pending_choice"),
    "get_settings": ("ports.settings_provider", "get_settings"),
    "have_token": ("forward_bridge.auth", "have_token"),
    "init_db": ("tg_bot.storage.schema", "init_db"),
    "make_series_fingerprints": ("domain.tmdb_match.fingerprint", "make_series_fingerprints"),
    "make_title_fingerprint": ("domain.tmdb_match.fingerprint", "make_title_fingerprint"),
    "parse_share_url": ("domain.share115.url", "parse_share_url"),
    "resolve_best_video_for_share": ("integrations.share115.share115_resolve", "resolve_best_video_for_share"),
    "tg_answer_callback": ("ports.tg_bot_api", "tg_answer_callback"),
    "tg_clear_keyboard": ("ports.tg_bot_api", "tg_clear_keyboard"),
    "tg_edit_message_kb": ("ports.tg_bot_api", "tg_edit_message_kb"),
    "tg_send_message": ("ports.tg_bot_api", "tg_send_message"),
    "tg_send_message_ret": ("ports.tg_bot_api", "tg_send_message_ret"),
    "upsert_mapping": ("tg_bot.storage.tables.share_map", "upsert_mapping"),
    "upsert_series_mapping": ("tg_bot.storage.tables.title_series", "upsert_series_mapping"),
    "upsert_title_mapping": ("tg_bot.storage.tables.title_series", "upsert_title_mapping"),
    "TgOutMessage": ("tg_bot.common.outmsg", "TgOutMessage"),
}


def _module_attr(module_name: str, attr_name: str) -> Any:
    return getattr(import_module(module_name), attr_name)


def __getattr__(name: str):
    if name in _LOCAL_EXPORTS:
        return _LOCAL_EXPORTS[name]
    if name == "CB_PREFIX":
        return str(_pick_ui_module().CB_PREFIX)
    if name in _EXPORT_MAP:
        module_name, attr_name = _EXPORT_MAP[name]
        return _module_attr(module_name, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"CB_PREFIX"} | set(_EXPORT_MAP) | set(_LOCAL_EXPORTS))


def compute_share_file_sig(*args, **kwargs):
    return _share_signatures_module().compute_share_file_sig_v2(*args, **kwargs)


def _build_pick_keyboard(*args, **kwargs):
    return _share_ui_module()._build_pick_keyboard(*args, **kwargs)


def _format_candidate_line(*args, **kwargs):
    return _share_format_module()._format_candidate_line(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    return await _share_usecase_module().handle_share_link(*args, **kwargs)


__all__ = [
    "CB_PREFIX",
    "Share115Client",
    "TgOutMessage",
    "_build_pick_keyboard",
    "_format_candidate_line",
    "_to_int",
    "biz",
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
]
