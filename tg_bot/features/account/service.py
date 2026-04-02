from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, Optional


def _acc_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.ACC)


def _views_module():
    return import_module("tg_bot.features.account.views")


def _handlers_module():
    return import_module("tg_bot.features.account.handlers")


def _callbacks_module():
    return import_module("tg_bot.features.account.callbacks")


def __getattr__(name: str):
    if name in {"ACC_CB_PREFIX", "_ACC_CB_PREFIX"}:
        return _acc_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"ACC_CB_PREFIX", "_ACC_CB_PREFIX"})


def mediahelp_need_config_or_relogin_msg() -> str:
    return _views_module().mediahelp_need_config_or_relogin_msg()


async def send_account_panel(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _handlers_module().send_account_panel(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


async def send_mediahelp_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _handlers_module().send_mediahelp_detail(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


async def send_cloud115_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _handlers_module().send_cloud115_detail(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


async def process_account_callback(cb: Dict[str, Any]) -> None:
    return await _callbacks_module().process_account_callback(cb)
