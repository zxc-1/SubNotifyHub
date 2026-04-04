from typing import Any

from ports.tg_bot_api import (
    tg_answer_callback as tg_answer_callback,
)
from ports.tg_bot_api import (
    tg_clear_keyboard as tg_clear_keyboard,
)
from ports.tg_bot_api import (
    tg_edit_message_kb as tg_edit_message_kb,
)
from ports.tg_bot_api import (
    tg_send_message as tg_send_message,
)
from tg_bot.common.session_manager import SESSION_MANAGER as SESSION_MANAGER

from .http_other_ui import _build_preview_keyboard as _build_preview_keyboard
from .http_other_usecase import (
    _H_SCOPE as _H_SCOPE,
)
from .http_other_usecase import (
    _H_SESSION_TTL_SEC as _H_SESSION_TTL_SEC,
)
from .http_other_usecase import (
    HTTP_OTHER_CB_PREFIX as HTTP_OTHER_CB_PREFIX,
)
from .http_other_usecase import (
    process_http_other_callback as process_http_other_callback,
)
from .http_other_usecase import (
    send_http_other_summary as send_http_other_summary,
)

def register_callbacks(reg: Any) -> None: ...
