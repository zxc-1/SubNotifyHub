"""115 cloud feature slice.

This package is the canonical import surface for Cloud115 Telegram-bot flows.

The dispatcher imports this module as a facade. Internal implementation lives in:
- tg_bot/features/cloud115/service.py
- tg_bot/features/cloud115/(qr_login, dir_browser, offdir_picker, etc)

Public behavior (prefixes, callback_data formats, command semantics) is preserved.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional, SupportsIndex

from tg_bot.callbacks.prefixes import CBPrefix as _CBPrefix
from tg_bot.features.cloud115.extract import (
    _decode_wrapped_link,
    _extract_cloud115_offline_urls,
    extract_cloud115_offline_urls,
)
from tg_bot.features.cloud115.offline_file_confirm import _process_115file_callback as _process_115file_callback
from tg_bot.features.cloud115.persistence import _persist_cloud115_cookie, _persist_cloud115_dir

if TYPE_CHECKING:
    from tg_bot.features.cloud115.qr_login import handle_cloud115_qrcode_login


class _LiveCBPrefix(str):
    _prefix_name: str

    def __new__(cls, name: str) -> "_LiveCBPrefix":
        value = getattr(_CBPrefix, name)
        instance = str.__new__(cls, str(value))
        instance._prefix_name = name
        return instance

    def _raw(self) -> object:
        from tg_bot.callbacks.prefixes import CBPrefix

        return getattr(CBPrefix, self._prefix_name)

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


_QR_CB_PREFIX = _LiveCBPrefix("C115_QR")
_QRSEL_CB_PREFIX = _LiveCBPrefix("C115_QRSEL")
_DIR_CB_PREFIX = _LiveCBPrefix("C115_DIR")
_OFFDIR_CB_PREFIX = _LiveCBPrefix("C115_OFFDIR")
_DUP_CB_PREFIX = _LiveCBPrefix("C115_DUP")
_COPY_CB_PREFIX = _LiveCBPrefix("C115_COPY")
QR_CB_PREFIX = _QR_CB_PREFIX
QRSEL_CB_PREFIX = _QRSEL_CB_PREFIX
DIR_CB_PREFIX = _DIR_CB_PREFIX
OFFDIR_CB_PREFIX = _OFFDIR_CB_PREFIX
DUP_CB_PREFIX = _DUP_CB_PREFIX
COPY_CB_PREFIX = _COPY_CB_PREFIX


# QR login


async def _process_115qr_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115qr_callback as _handler

    return await _handler(cb)


async def _process_115qrsel_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115qrsel_callback as _handler

    return await _handler(cb)


async def process_115qr_callback(cb: dict[str, Any]) -> None:
    return await _process_115qr_callback(cb)


async def process_115qrsel_callback(cb: dict[str, Any]) -> None:
    return await _process_115qrsel_callback(cb)


# Directory browser


async def _process_115dir_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115dir_callback as _handler

    return await _handler(cb)


async def process_115dir_callback(cb: dict[str, Any]) -> None:
    return await _process_115dir_callback(cb)


# Per-submission directory picker


async def _process_115offdir_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115offdir_callback as _handler

    return await _handler(cb)


async def process_115offdir_callback(cb: dict[str, Any]) -> None:
    return await _process_115offdir_callback(cb)


# Offline helpers


async def _process_115dup_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115dup_callback as _handler

    return await _handler(cb)


async def _process_115copy_callback(cb: dict[str, Any]) -> None:
    from tg_bot.features.cloud115.callback_flows import _process_115copy_callback as _handler

    return await _handler(cb)


async def process_115dup_callback(cb: dict[str, Any]) -> None:
    return await _process_115dup_callback(cb)


async def process_115copy_callback(cb: dict[str, Any]) -> None:
    return await _process_115copy_callback(cb)


# Small commands


async def handle_cloud115_offline(
    chat_id: int,
    urls: list[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> Any:
    from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline as _handle_cloud115_offline

    return await _handle_cloud115_offline(
        chat_id,
        urls,
        wp_path_id_override=wp_path_id_override,
        user_id=user_id,
    )


async def handle_cloud115_offline_result(
    chat_id: int,
    urls: list[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> Any:
    from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline_result as _handle_cloud115_offline_result

    return await _handle_cloud115_offline_result(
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
) -> Optional[int]:
    from tg_bot.features.cloud115.offdir_picker import start_offdir_picker as _start_offdir_picker

    return await _start_offdir_picker(
        chat_id,
        user_id,
        urls,
        edit_message_id=edit_message_id,
    )


async def handle_cloud115_qrcode_login(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    from tg_bot.features.cloud115.qr_login import handle_cloud115_qrcode_login as _handle_cloud115_qrcode_login

    return await _handle_cloud115_qrcode_login(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


async def _handle_cmd_dir(chat_id: int, user_id: int) -> None:
    from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl

    return await _start_dir_browser_impl(chat_id, user_id, edit_message_id=None)


async def handle_cmd_dir(chat_id: int, user_id: int) -> None:
    return await _handle_cmd_dir(chat_id, user_id)


async def _handle_cmd_queue(chat_id: int) -> None:
    from tg_bot.features.cloud115.queue import show_queue_overview

    return await show_queue_overview(chat_id)


async def handle_cmd_queue(chat_id: int) -> None:
    return await _handle_cmd_queue(chat_id)


async def _start_dir_browser(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl

    return await _start_dir_browser_impl(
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
    "handle_cloud115_offline_result",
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
    from tg_bot.callbacks.prefixes import CBPrefix
    from tg_bot.features.cloud115.offline_file_confirm import _process_115file_callback as _process_file_callback

    reg.add_prefix(CBPrefix.C115_QRSEL, process_115qrsel_callback, name="115_qrsel")
    reg.add_prefix(CBPrefix.C115_QR, process_115qr_callback, name="115_qr")
    reg.add_prefix(CBPrefix.C115_DIR, process_115dir_callback, name="115_dir")
    reg.add_prefix(CBPrefix.C115_OFFDIR, process_115offdir_callback, name="115_offdir")
    reg.add_prefix(CBPrefix.C115_DUP, process_115dup_callback, name="115_dup")
    reg.add_prefix(CBPrefix.C115_COPY, process_115copy_callback, name="115_copy")
    reg.add_prefix(CBPrefix.C115_FILE, _process_file_callback, name="115_file")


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


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
