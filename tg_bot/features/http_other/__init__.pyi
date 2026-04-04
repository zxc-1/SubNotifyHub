from typing import Any

from .callbacks import HTTP_OTHER_CB_PREFIX as HTTP_OTHER_CB_PREFIX
from .callbacks import process_http_other_callback as process_http_other_callback
from .handlers import send_http_other_summary as send_http_other_summary

def register_callbacks(reg: Any) -> None: ...

