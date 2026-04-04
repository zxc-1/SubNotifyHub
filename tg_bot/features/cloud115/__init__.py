"""115 cloud feature slice.

This package is the canonical import surface for Cloud115 Telegram-bot flows.

The dispatcher imports this module as a facade. Internal implementation lives in:
- tg_bot/features/cloud115/service.py
- tg_bot/features/cloud115/(qr_login, dir_browser, offdir_picker, etc)

Public behavior (prefixes, callback_data formats, command semantics) is preserved.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    import tg_bot.features.cloud115.extract as _extract
    import tg_bot.features.cloud115.persistence as _persistence
    from tg_bot.callbacks import prefixes as _prefixes

    _decode_wrapped_link = _extract._decode_wrapped_link
    _extract_cloud115_offline_urls = _extract._extract_cloud115_offline_urls
    extract_cloud115_offline_urls = _extract.extract_cloud115_offline_urls
    _persist_cloud115_cookie = _persistence._persist_cloud115_cookie
    _persist_cloud115_dir = _persistence._persist_cloud115_dir

    QR_CB_PREFIX = _prefixes.CBPrefix.C115_QR
    QRSEL_CB_PREFIX = _prefixes.CBPrefix.C115_QRSEL
    DIR_CB_PREFIX = _prefixes.CBPrefix.C115_DIR
    OFFDIR_CB_PREFIX = _prefixes.CBPrefix.C115_OFFDIR
    DUP_CB_PREFIX = _prefixes.CBPrefix.C115_DUP
    COPY_CB_PREFIX = _prefixes.CBPrefix.C115_COPY
    _QR_CB_PREFIX = _prefixes.CBPrefix.C115_QR
    _QRSEL_CB_PREFIX = _prefixes.CBPrefix.C115_QRSEL
    _DIR_CB_PREFIX = _prefixes.CBPrefix.C115_DIR
    _OFFDIR_CB_PREFIX = _prefixes.CBPrefix.C115_OFFDIR
    _DUP_CB_PREFIX = _prefixes.CBPrefix.C115_DUP
    _COPY_CB_PREFIX = _prefixes.CBPrefix.C115_COPY

_EXTRACT_EXPORTS = {
    "_decode_wrapped_link",
    "_extract_cloud115_offline_urls",
    "extract_cloud115_offline_urls",
}

_OFFLINE_FILE_CONFIRM_EXPORTS = {
    "_process_115file_callback",
}

_PERSISTENCE_EXPORTS = {
    "_persist_cloud115_cookie",
    "_persist_cloud115_dir",
}

_PREFIX_EXPORTS = {
    "_COPY_CB_PREFIX",
    "_DIR_CB_PREFIX",
    "_DUP_CB_PREFIX",
    "_OFFDIR_CB_PREFIX",
    "_QR_CB_PREFIX",
    "_QRSEL_CB_PREFIX",
}

_PUBLIC_PREFIX_ALIAS_MAP = {
    "QR_CB_PREFIX": "_QR_CB_PREFIX",
    "QRSEL_CB_PREFIX": "_QRSEL_CB_PREFIX",
    "DIR_CB_PREFIX": "_DIR_CB_PREFIX",
    "OFFDIR_CB_PREFIX": "_OFFDIR_CB_PREFIX",
    "DUP_CB_PREFIX": "_DUP_CB_PREFIX",
    "COPY_CB_PREFIX": "_COPY_CB_PREFIX",
}


def _extract_module():
    return import_module("tg_bot.features.cloud115.extract")


def _offline_file_confirm_module():
    return import_module("tg_bot.features.cloud115.offline_file_confirm")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


def _offline_submit_module():
    return import_module("tg_bot.features.cloud115.offline_submit")


def _callback_flows_module():
    return import_module("tg_bot.features.cloud115.callback_flows")


def _dir_browser_module():
    return import_module("tg_bot.features.cloud115.dir_browser")


def _offdir_picker_module():
    return import_module("tg_bot.features.cloud115.offdir_picker")


def _qr_login_module():
    return import_module("tg_bot.features.cloud115.qr_login")


def _queue_module():
    return import_module("tg_bot.features.cloud115.queue")


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _extract_attr(name: str):
    return getattr(_extract_module(), name)


def _offline_file_confirm_attr(name: str):
    return getattr(_offline_file_confirm_module(), name)


def _persistence_attr(name: str):
    return getattr(_persistence_module(), name)


def _prefix_attr(name: str):
    return {
        "_QR_CB_PREFIX": _prefixes_module().CBPrefix.C115_QR,
        "_QRSEL_CB_PREFIX": _prefixes_module().CBPrefix.C115_QRSEL,
        "_DIR_CB_PREFIX": _prefixes_module().CBPrefix.C115_DIR,
        "_OFFDIR_CB_PREFIX": _prefixes_module().CBPrefix.C115_OFFDIR,
        "_DUP_CB_PREFIX": _prefixes_module().CBPrefix.C115_DUP,
        "_COPY_CB_PREFIX": _prefixes_module().CBPrefix.C115_COPY,
    }[name]


def _public_prefix_alias(name: str):
    return _prefix_attr(_PUBLIC_PREFIX_ALIAS_MAP[name])


# QR login


async def _process_115qr_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qr_callback(cb)


async def _process_115qrsel_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qrsel_callback(cb)


async def process_115qr_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qr_callback(cb)


async def process_115qrsel_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qrsel_callback(cb)


# Directory browser


async def _process_115dir_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dir_callback(cb)


async def process_115dir_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dir_callback(cb)


# Per-submission directory picker


async def _process_115offdir_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115offdir_callback(cb)


async def process_115offdir_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115offdir_callback(cb)


# Offline helpers


async def _process_115dup_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dup_callback(cb)


async def _process_115copy_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115copy_callback(cb)


async def process_115dup_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115dup_callback(cb)


async def process_115copy_callback(cb: dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115copy_callback(cb)


# Small commands


async def handle_cloud115_offline(
    chat_id: int,
    urls: list[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> Any:
    return await _offline_submit_module().handle_cloud115_offline(
        chat_id,
        urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )


async def start_offdir_picker(
    chat_id: int,
    user_id: int,
    urls: list[str],
    *,
    edit_message_id: Optional[int] = None,
) -> None:
    return await _offdir_picker_module().start_offdir_picker(
        chat_id,
        user_id,
        urls,
        edit_message_id=edit_message_id,
    )


async def handle_cloud115_qrcode_login(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _qr_login_module().handle_cloud115_qrcode_login(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


async def _handle_cmd_dir(chat_id: int, user_id: int) -> None:
    return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)


async def handle_cmd_dir(chat_id: int, user_id: int) -> None:
    return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)


async def _handle_cmd_queue(chat_id: int) -> None:
    return await _queue_module().show_queue_overview(chat_id)


async def handle_cmd_queue(chat_id: int) -> None:
    return await _queue_module().show_queue_overview(chat_id)


async def _start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _dir_browser_module()._start_dir_browser(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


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
    reg.add_prefix(_public_prefix_alias("QRSEL_CB_PREFIX"), process_115qrsel_callback, name="115_qrsel")
    reg.add_prefix(_public_prefix_alias("QR_CB_PREFIX"), process_115qr_callback, name="115_qr")
    reg.add_prefix(_public_prefix_alias("DIR_CB_PREFIX"), process_115dir_callback, name="115_dir")
    reg.add_prefix(_public_prefix_alias("OFFDIR_CB_PREFIX"), process_115offdir_callback, name="115_offdir")
    reg.add_prefix(_public_prefix_alias("DUP_CB_PREFIX"), process_115dup_callback, name="115_dup")
    reg.add_prefix(_public_prefix_alias("COPY_CB_PREFIX"), process_115copy_callback, name="115_copy")
    reg.add_prefix(_prefixes_module().CBPrefix.C115_FILE, _offline_file_confirm_attr("_process_115file_callback"), name="115_file")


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


def __getattr__(name: str):
    if name in _EXTRACT_EXPORTS:
        return _extract_attr(name)
    if name in _OFFLINE_FILE_CONFIRM_EXPORTS:
        return _offline_file_confirm_attr(name)
    if name in _PERSISTENCE_EXPORTS:
        return _persistence_attr(name)
    if name in _PREFIX_EXPORTS:
        return _prefix_attr(name)
    if name in _PUBLIC_PREFIX_ALIAS_MAP:
        return _public_prefix_alias(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
