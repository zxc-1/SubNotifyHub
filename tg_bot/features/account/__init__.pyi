from typing import Any

from .callbacks import ACC_CB_PREFIX as ACC_CB_PREFIX
from .callbacks import process_account_callback as process_account_callback
from .handlers import send_account_panel as send_account_panel
from .views import mediahelp_need_config_or_relogin_msg as mediahelp_need_config_or_relogin_msg

def register_callbacks(reg: Any) -> None: ...
def register_commands(
    reg: Any,
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    args: Any,
    arg_text: str,
) -> None: ...

