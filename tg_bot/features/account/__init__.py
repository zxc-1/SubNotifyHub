"""Account feature slice.

Dispatcher and other callers should only import from this package.

Public API is explicit and stable.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    import tg_bot.features.account.callbacks as _callbacks
    import tg_bot.features.account.handlers as _handlers
    import tg_bot.features.account.views as _views

    ACC_CB_PREFIX = _callbacks.ACC_CB_PREFIX
    process_account_callback = _callbacks.process_account_callback
    send_account_panel = _handlers.send_account_panel
    mediahelp_need_config_or_relogin_msg = _views.mediahelp_need_config_or_relogin_msg


def _callbacks_module() -> ModuleType:
    return import_module("tg_bot.features.account.callbacks")


def _handlers_module() -> ModuleType:
    return import_module("tg_bot.features.account.handlers")


def _views_module() -> ModuleType:
    return import_module("tg_bot.features.account.views")


async def process_account_callback(cb) -> None:
    return await _callbacks_module().process_account_callback(cb)


async def send_account_panel(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    return await _handlers_module().send_account_panel(
        chat_id,
        user_id,
        edit_message_id=edit_message_id,
    )


def mediahelp_need_config_or_relogin_msg() -> str:
    return _views_module().mediahelp_need_config_or_relogin_msg()


__all__ = ["ACC_CB_PREFIX", "process_account_callback", "send_account_panel", "mediahelp_need_config_or_relogin_msg"]


def __getattr__(name: str):
    if name == "ACC_CB_PREFIX":
        return _callbacks_module().ACC_CB_PREFIX
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def register_callbacks(reg) -> None:
    reg.add_prefix(_callbacks_module().ACC_CB_PREFIX, process_account_callback, name="account")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_account() -> None:
        await send_account_panel(chat_id, user_id)

    reg.add(["account", "status", "me", "info"], _cmd_account)
