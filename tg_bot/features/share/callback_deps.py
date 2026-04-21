from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable


@dataclass(slots=True)
class ShareCallbackDeps:
    cb_prefix: Callable[[], str]
    build_share_entry_trace: Callable[[int | None], dict[str, Any]]
    to_int: Callable[..., Any]
    compute_share_file_sig: Callable[..., Any]
    delete_pending_choice: Callable[..., Any]
    fetch_tmdb_detail: Callable[..., Awaitable[Any]]
    get_pending_choice: Callable[..., Any]
    get_settings: Callable[..., Any]
    handle_share_link: Callable[..., Awaitable[Any]]
    have_token: Callable[..., Any]
    init_db: Callable[..., Any]
    make_series_fingerprints: Callable[..., Any]
    make_title_fingerprint: Callable[..., Any]
    resolve_best_video_for_share: Callable[..., Awaitable[Any]]
    tg_answer_callback: Callable[..., Awaitable[Any]]
    tg_clear_keyboard: Callable[..., Awaitable[Any]]
    tg_edit_message_kb: Callable[..., Awaitable[Any]]
    tg_send_message: Callable[..., Awaitable[Any]]
    build_subscribe_payload: Callable[..., Awaitable[Any]]
    create_mediahelp_sub_task: Callable[..., Awaitable[Any]]
    upsert_mapping: Callable[..., Any]
    upsert_series_mapping: Callable[..., Any]
    upsert_title_mapping: Callable[..., Any]
    share115_client_cls: Callable[[], type[Any]]
    run_map_command: Callable[..., Awaitable[Any]]
    run_unbind_command: Callable[..., Awaitable[Any]]


def build_share_callback_deps() -> ShareCallbackDeps:
    return ShareCallbackDeps(
        cb_prefix=_cb_prefix,
        build_share_entry_trace=build_share_entry_trace,
        to_int=to_int,
        compute_share_file_sig=compute_share_file_sig,
        delete_pending_choice=delete_pending_choice,
        fetch_tmdb_detail=fetch_tmdb_detail,
        get_pending_choice=get_pending_choice,
        get_settings=get_settings,
        handle_share_link=handle_share_link,
        have_token=have_token,
        init_db=init_db,
        make_series_fingerprints=make_series_fingerprints,
        make_title_fingerprint=make_title_fingerprint,
        resolve_best_video_for_share=resolve_best_video_for_share,
        tg_answer_callback=tg_answer_callback,
        tg_clear_keyboard=tg_clear_keyboard,
        tg_edit_message_kb=tg_edit_message_kb,
        tg_send_message=tg_send_message,
        build_subscribe_payload=build_subscribe_payload,
        create_mediahelp_sub_task=create_mediahelp_sub_task,
        upsert_mapping=upsert_mapping,
        upsert_series_mapping=upsert_series_mapping,
        upsert_title_mapping=upsert_title_mapping,
        share115_client_cls=share115_client_cls,
        run_map_command=run_map_command,
        run_unbind_command=run_unbind_command,
    )


def _cb_prefix() -> str:
    from tg_bot.common import pick_ui as pick_ui_module

    return str(pick_ui_module.CB_PREFIX)


def build_share_entry_trace(tmdb_id: int | None) -> dict[str, Any]:
    from tg_bot.features.share import share_submit_workflow as share_submit_workflow_module

    return share_submit_workflow_module.build_share_entry_trace(tmdb_id)


def to_int(*args, **kwargs):
    from tg_bot.features.share import share_format as share_format_module

    return share_format_module._to_int(*args, **kwargs)


def compute_share_file_sig(*args, **kwargs):
    from tg_bot.features.share import share_signatures as share_signatures_module

    return share_signatures_module.compute_share_file_sig_v2(*args, **kwargs)


def delete_pending_choice(*args, **kwargs):
    from tg_bot.storage.tables import pending_choice as pending_choice_module

    return pending_choice_module.delete_pending_choice(*args, **kwargs)


async def fetch_tmdb_detail(*args, **kwargs):
    from integrations.tmdb_match import client as tmdb_client_module

    return await tmdb_client_module.fetch_tmdb_detail(*args, **kwargs)


def get_pending_choice(*args, **kwargs):
    from tg_bot.storage.tables import pending_choice as pending_choice_module

    return pending_choice_module.get_pending_choice(*args, **kwargs)


def get_settings(*args, **kwargs):
    from ports import settings_provider as settings_provider_module

    return settings_provider_module.get_settings(*args, **kwargs)


async def handle_share_link(*args, **kwargs):
    from tg_bot.features.share import share_usecase as share_usecase_module

    return await share_usecase_module.handle_share_link(*args, **kwargs)


def have_token(*args, **kwargs):
    from forward_bridge import auth as forward_auth_module

    return forward_auth_module.have_token(*args, **kwargs)


def init_db(*args, **kwargs):
    from tg_bot.storage import schema as storage_schema_module

    return storage_schema_module.init_db(*args, **kwargs)


def make_series_fingerprints(*args, **kwargs):
    from domain.tmdb_match import fingerprint as tmdb_fingerprint_module

    return tmdb_fingerprint_module.make_series_fingerprints(*args, **kwargs)


def make_title_fingerprint(*args, **kwargs):
    from domain.tmdb_match import fingerprint as tmdb_fingerprint_module

    return tmdb_fingerprint_module.make_title_fingerprint(*args, **kwargs)


async def resolve_best_video_for_share(*args, **kwargs):
    from integrations.share115 import share115_resolve as share115_resolve_module

    return await share115_resolve_module.resolve_best_video_for_share(*args, **kwargs)


async def tg_answer_callback(*args, **kwargs):
    from ports import tg_bot_api as tg_bot_api_module

    return await tg_bot_api_module.tg_answer_callback(*args, **kwargs)


async def tg_clear_keyboard(*args, **kwargs):
    from ports import tg_bot_api as tg_bot_api_module

    return await tg_bot_api_module.tg_clear_keyboard(*args, **kwargs)


async def tg_edit_message_kb(*args, **kwargs):
    from ports import tg_bot_api as tg_bot_api_module

    return await tg_bot_api_module.tg_edit_message_kb(*args, **kwargs)


async def tg_send_message(*args, **kwargs):
    from ports import tg_bot_api as tg_bot_api_module

    return await tg_bot_api_module.tg_send_message(*args, **kwargs)


async def build_subscribe_payload(*args, **kwargs):
    from forward_bridge.subscription_api import build_payload as build_payload

    return await build_payload(*args, **kwargs)


async def create_mediahelp_sub_task(*args, **kwargs):
    from forward_bridge import subscriptions_tasks as subscriptions_tasks_module

    return await subscriptions_tasks_module.create_mediahelp_sub_task(*args, **kwargs)


def upsert_mapping(*args, **kwargs):
    from tg_bot.storage.tables import share_map as share_map_module

    return share_map_module.upsert_mapping(*args, **kwargs)


def upsert_series_mapping(*args, **kwargs):
    from tg_bot.storage.tables import title_series as title_series_module

    return title_series_module.upsert_series_mapping(*args, **kwargs)


def upsert_title_mapping(*args, **kwargs):
    from tg_bot.storage.tables import title_series as title_series_module

    return title_series_module.upsert_title_mapping(*args, **kwargs)


def share115_client_cls():
    from integrations.share115 import share115_client as share115_client_module

    return share115_client_module.Share115Client


async def run_map_command(*args, **kwargs):
    from tg_bot.features.share import command_flow as command_flow_module

    return await command_flow_module.run_map_command(*args, **kwargs)


async def run_unbind_command(*args, **kwargs):
    from tg_bot.features.share import command_flow as command_flow_module

    return await command_flow_module.run_unbind_command(*args, **kwargs)
