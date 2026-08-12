from typing import Any

from tg_bot.callbacks.prefixes import CBPrefix as _CBPrefix

from .callbacks import process_hdhive_callback as process_hdhive_callback
from .handlers import handle_hdhive_link as handle_hdhive_link
from .handlers import handle_hdhive_link_result as handle_hdhive_link_result
from .handlers import is_hdhive_url as is_hdhive_url

HDHIVE_CB_PREFIX = _CBPrefix.HDHIVE

def register_callbacks(reg: Any) -> None: ...
