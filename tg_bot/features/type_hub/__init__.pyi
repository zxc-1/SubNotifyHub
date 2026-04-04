from typing import Any

from tg_bot.callbacks.prefixes import CBPrefix as _CBPrefix

from .callbacks import process_type_hub_callback as process_type_hub_callback

TYPE_HUB_CB_PREFIX = _CBPrefix.TYPE_HUB

def register_callbacks(reg: Any) -> None: ...

