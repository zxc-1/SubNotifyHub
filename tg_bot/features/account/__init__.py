"""Account feature slice.

Dispatcher and other callers should only import from this package.

Public API is explicit and stable.
"""

from .callbacks import ACC_CB_PREFIX, process_account_callback
from .handlers import send_account_panel
from .views import mediahelp_need_config_or_relogin_msg

__all__ = ["ACC_CB_PREFIX", "process_account_callback", "send_account_panel", "mediahelp_need_config_or_relogin_msg"]


def register_callbacks(reg) -> None:
    reg.add_prefix(ACC_CB_PREFIX, process_account_callback, name="account")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    async def _cmd_account() -> None:
        await send_account_panel(chat_id, user_id)

    reg.add(["account", "status", "me", "info"], _cmd_account)
