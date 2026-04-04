from typing import Any

from tg_bot.callbacks.prefixes import CBPrefix as _CBPrefix

from .handlers import (
    handle_cmd_cdeliver as handle_cmd_cdeliver,
)
from .handlers import (
    handle_cmd_crawler as handle_cmd_crawler,
)
from .handlers import (
    handle_cmd_crun as handle_cmd_crun,
)
from .handlers import (
    handle_cmd_csearch as handle_cmd_csearch,
)
from .handlers import (
    process_crawler_callback as process_crawler_callback,
)

CB_PREFIX = _CBPrefix.CRAWLER

def register_callbacks(reg: Any) -> None: ...
def register_commands(
    reg: Any,
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    args: list[str],
    arg_text: str,
) -> None: ...

