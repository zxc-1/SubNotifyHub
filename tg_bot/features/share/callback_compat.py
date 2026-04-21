from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any


def _share_submit_workflow_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_submit_workflow")


def build_share_entry_trace(tmdb_id: int | None) -> dict[str, Any]:
    return _share_submit_workflow_module().build_share_entry_trace(tmdb_id)


def _pick_ui_module() -> ModuleType:
    return import_module("tg_bot.common.pick_ui")


def _share_format_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_format")


def _share_signatures_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_signatures")


def _pending_choice_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.pending_choice")


def _tmdb_client_module() -> ModuleType:
    return import_module("integrations.tmdb_match.client")


def _settings_provider_module() -> ModuleType:
    return import_module("ports.settings_provider")


def _share_usecase_module() -> ModuleType:
    return import_module("tg_bot.features.share.share_usecase")


def _forward_auth_module() -> ModuleType:
    return import_module("forward_bridge.auth")


def _storage_schema_module() -> ModuleType:
    return import_module("tg_bot.storage.schema")


def _tmdb_fingerprint_module() -> ModuleType:
    return import_module("domain.tmdb_match.fingerprint")


def _share115_client_module() -> ModuleType:
    return import_module("integrations.share115.share115_client")


def _share115_resolve_module() -> ModuleType:
    return import_module("integrations.share115.share115_resolve")


def _tg_bot_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _subscriptions_module() -> ModuleType:
    return import_module("forward_bridge.subscriptions")


def _subscriptions_tasks_module() -> ModuleType:
    return import_module("forward_bridge.subscriptions_tasks")


def _share_map_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.share_map")


def _title_series_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.title_series")


def _command_flow_module() -> ModuleType:
    return import_module("tg_bot.features.share.command_flow")


def _cb_prefix() -> str:
    return str(_pick_ui_module().CB_PREFIX)


class _LivePrefixProxy:
    def __str__(self) -> str:
        return _cb_prefix()

    def __repr__(self) -> str:
        return repr(_cb_prefix())

    def __eq__(self, other: object) -> bool:
        return _cb_prefix() == other

    def __hash__(self) -> int:
        return hash(_cb_prefix())

    def __add__(self, other: object) -> str:
        return _cb_prefix() + str(other)

    def __radd__(self, other: object) -> str:
        return str(other) + _cb_prefix()

    def __contains__(self, item: object) -> bool:
        return str(item) in _cb_prefix()

    def __len__(self) -> int:
        return len(_cb_prefix())

    def __bool__(self) -> bool:
        return bool(_cb_prefix())

    def startswith(self, prefix: str | tuple[str, ...], start: int = 0, end: int | None = None) -> bool:
        if end is None:
            return _cb_prefix().startswith(prefix, start)
        return _cb_prefix().startswith(prefix, start, end)

    def endswith(self, suffix: str | tuple[str, ...], start: int = 0, end: int | None = None) -> bool:
        if end is None:
            return _cb_prefix().endswith(suffix, start)
        return _cb_prefix().endswith(suffix, start, end)


CB_PREFIX = _LivePrefixProxy()


def _to_int(*args, **kwargs):
    return _share_format_module()._to_int(*args, **kwargs)


def compute_share_file_sig(*args, **kwargs):
    return _share_signatures_module().compute_share_file_sig_v2(*args, **kwargs)


def delete_pending_choice(*args, **kwargs):
    return _pending_choice_module().delete_pending_choice(*args, **kwargs)


async def fetch_tmdb_detail(*args, **kwargs):
    return await _tmdb_client_module().fetch_tmdb_detail(*args, **kwargs)


def get_pending_choice(*args, **kwargs):
    return _pending_choice_module().get_pending_choice(*args, **kwargs)


def get_settings(*args, **kwargs):
    return _settings_provider_module().get_settings(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    return await _share_usecase_module().handle_share_link(*args, **kwargs)


def have_token(*args, **kwargs):
    return _forward_auth_module().have_token(*args, **kwargs)


def init_db(*args, **kwargs):
    return _storage_schema_module().init_db(*args, **kwargs)


def make_series_fingerprints(*args, **kwargs):
    return _tmdb_fingerprint_module().make_series_fingerprints(*args, **kwargs)


def make_title_fingerprint(*args, **kwargs):
    return _tmdb_fingerprint_module().make_title_fingerprint(*args, **kwargs)


async def resolve_best_video_for_share(*args, **kwargs):
    return await _share115_resolve_module().resolve_best_video_for_share(*args, **kwargs)


async def tg_answer_callback(*args, **kwargs):
    return await _tg_bot_api_module().tg_answer_callback(*args, **kwargs)


async def tg_clear_keyboard(*args, **kwargs):
    return await _tg_bot_api_module().tg_clear_keyboard(*args, **kwargs)


async def tg_edit_message_kb(*args, **kwargs):
    return await _tg_bot_api_module().tg_edit_message_kb(*args, **kwargs)


async def tg_send_message(*args, **kwargs):
    return await _tg_bot_api_module().tg_send_message(*args, **kwargs)


async def build_subscribe_payload(*args, **kwargs):
    return await _subscriptions_module().build_subscribe_payload(*args, **kwargs)


async def create_mediahelp_sub_task(*args, **kwargs):
    return await _subscriptions_tasks_module().create_mediahelp_sub_task(*args, **kwargs)


def upsert_mapping(*args, **kwargs):
    return _share_map_module().upsert_mapping(*args, **kwargs)


def upsert_series_mapping(*args, **kwargs):
    return _title_series_module().upsert_series_mapping(*args, **kwargs)


def upsert_title_mapping(*args, **kwargs):
    return _title_series_module().upsert_title_mapping(*args, **kwargs)


async def run_map_command(*args, **kwargs):
    return await _command_flow_module().run_map_command(*args, **kwargs)


async def run_unbind_command(*args, **kwargs):
    return await _command_flow_module().run_unbind_command(*args, **kwargs)


def share115_client_cls():
    return _share115_client_module().Share115Client


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _pick_ui_module().CB_PREFIX
    if name == "Share115Client":
        return _share115_client_module().Share115Client
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
