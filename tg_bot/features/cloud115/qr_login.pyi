from typing import Optional

from ports.tg_bot_api import tg_delete_message as tg_delete_message
from tg_bot.common.session_manager import SESSION_MANAGER as SESSION_MANAGER

from .qr_login import (
    _process_115qr_callback as _process_115qr_callback,
)
from .qr_login import (
    _process_115qr_callback_impl as _process_115qr_callback_impl,
)
from .qr_login import (
    _process_115qrsel_callback as _process_115qrsel_callback,
)
from .qr_login import (
    _process_115qrsel_callback_impl as _process_115qrsel_callback_impl,
)

async def handle_cloud115_qrcode_login(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = ...) -> None: ...
