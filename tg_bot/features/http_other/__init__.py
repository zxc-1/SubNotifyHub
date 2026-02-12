"""HTTP-other (H) feature slice (facade).

Stable public surface for the dispatcher.
Implementation: tg_bot.features.http_other.service
"""

from .callbacks import HTTP_OTHER_CB_PREFIX, process_http_other_callback
from .handlers import send_http_other_summary

__all__ = [
    "HTTP_OTHER_CB_PREFIX",
    "process_http_other_callback",
    "send_http_other_summary",
]


def register_callbacks(reg) -> None:
    reg.add_prefix(HTTP_OTHER_CB_PREFIX, process_http_other_callback, name="http_other")
