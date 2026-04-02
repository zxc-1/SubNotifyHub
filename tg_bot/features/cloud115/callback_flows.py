"""Exact-name callback routing layer for Cloud115 Telegram callbacks."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Awaitable, Callable, Dict

CallbackHandler = Callable[[Dict[str, Any]], Awaitable[None]]

_PREFIX_EXPORTS = {
    "_DUP_CB_PREFIX": "C115_DUP",
    "_OFFDIR_CB_PREFIX": "C115_OFFDIR",
    "_DIR_CB_PREFIX": "C115_DIR",
    "_COPY_CB_PREFIX": "C115_COPY",
    "_QR_CB_PREFIX": "C115_QR",
    "_QRSEL_CB_PREFIX": "C115_QRSEL",
}


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _prefix_attr(name: str) -> str:
    return getattr(_prefixes_module().CBPrefix, _PREFIX_EXPORTS[name])


def _parse_callback_data(cb: Dict[str, Any]) -> str:
    return str((cb or {}).get("data") or "")


def _authorize_callback(cb: Dict[str, Any], *, prefix: str) -> bool:
    return isinstance(cb, dict) and _parse_callback_data(cb).startswith(prefix)


async def _finalize_callback(cb: Dict[str, Any], *, handled: bool) -> None:
    del cb, handled


async def _route_callback(cb: Dict[str, Any], *, prefix: str, handler: CallbackHandler) -> None:
    if not _authorize_callback(cb, prefix=prefix):
        return
    await handler(cb)
    await _finalize_callback(cb, handled=True)


async def _process_115dup_callback(cb: Dict[str, Any]) -> None:
    from .dedup import _process_115dup_callback_impl

    await _route_callback(cb, prefix=_prefix_attr("_DUP_CB_PREFIX"), handler=_process_115dup_callback_impl)


async def _process_115offdir_callback(cb: Dict[str, Any]) -> None:
    from .offdir_picker import _process_115offdir_callback_impl

    await _route_callback(cb, prefix=_prefix_attr("_OFFDIR_CB_PREFIX"), handler=_process_115offdir_callback_impl)


async def _process_115dir_callback(cb: Dict[str, Any]) -> None:
    from .dir_browser import _process_115dir_callback

    await _route_callback(cb, prefix=_prefix_attr("_DIR_CB_PREFIX"), handler=_process_115dir_callback)


async def _process_115copy_callback(cb: Dict[str, Any]) -> None:
    from .copy_link import _process_115copy_callback

    await _route_callback(cb, prefix=_prefix_attr("_COPY_CB_PREFIX"), handler=_process_115copy_callback)


async def _process_115qr_callback(cb: Dict[str, Any]) -> None:
    from .qr_login import _process_115qr_callback_impl

    await _route_callback(cb, prefix=_prefix_attr("_QR_CB_PREFIX"), handler=_process_115qr_callback_impl)


async def _process_115qrsel_callback(cb: Dict[str, Any]) -> None:
    from .qr_login import _process_115qrsel_callback_impl

    await _route_callback(cb, prefix=_prefix_attr("_QRSEL_CB_PREFIX"), handler=_process_115qrsel_callback_impl)


__all__ = [
    "_process_115dup_callback",
    "_process_115offdir_callback",
    "_process_115dir_callback",
    "_process_115copy_callback",
    "_process_115qr_callback",
    "_process_115qrsel_callback",
]
