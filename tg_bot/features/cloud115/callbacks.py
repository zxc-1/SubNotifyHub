"""Cloud115 Telegram-bot feature: callback processors (inline keyboards)."""

from __future__ import annotations

from importlib import import_module

_PREFIX_EXPORTS = {
    "_QR_CB_PREFIX": "C115_QR",
    "_QRSEL_CB_PREFIX": "C115_QRSEL",
    "_DIR_CB_PREFIX": "C115_DIR",
    "_OFFDIR_CB_PREFIX": "C115_OFFDIR",
    "_DUP_CB_PREFIX": "C115_DUP",
    "_COPY_CB_PREFIX": "C115_COPY",
}

_QR_CB_PREFIX: str
_QRSEL_CB_PREFIX: str
_DIR_CB_PREFIX: str
_OFFDIR_CB_PREFIX: str
_DUP_CB_PREFIX: str
_COPY_CB_PREFIX: str


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _callback_flows_module():
    return import_module("tg_bot.features.cloud115.callback_flows")


def _prefix_attr(name: str):
    return getattr(_prefixes_module().CBPrefix, _PREFIX_EXPORTS[name])


async def _process_115qr_callback(cb):
    await _callback_flows_module()._process_115qr_callback(cb)


async def _process_115qrsel_callback(cb):
    await _callback_flows_module()._process_115qrsel_callback(cb)


async def _process_115offdir_callback(cb):
    await _callback_flows_module()._process_115offdir_callback(cb)


async def _process_115dup_callback(cb):
    await _callback_flows_module()._process_115dup_callback(cb)


async def _process_115dir_callback(cb):
    await _callback_flows_module()._process_115dir_callback(cb)


async def _process_115copy_callback(cb):
    await _callback_flows_module()._process_115copy_callback(cb)


__all__ = [
    "_QR_CB_PREFIX",
    "_QRSEL_CB_PREFIX",
    "_DIR_CB_PREFIX",
    "_OFFDIR_CB_PREFIX",
    "_DUP_CB_PREFIX",
    "_COPY_CB_PREFIX",
    "_process_115qr_callback",
    "_process_115qrsel_callback",
    "_process_115dir_callback",
    "_process_115offdir_callback",
    "_process_115dup_callback",
    "_process_115copy_callback",
]


def __getattr__(name: str):
    if name in _PREFIX_EXPORTS:
        return _prefix_attr(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
