from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urlsplit

from core.log_helper import log_helper
from core.logging import get_biz_logger

biz = get_biz_logger("notifier.service.enrich_covers")


def safe_url_for_log(url: Optional[str]) -> str:
    if not url:
        return ""
    try:
        split = urlsplit(str(url))
        return f"{split.scheme}://{split.netloc}{split.path}"
    except Exception:
        return "<invalid-url>"


@log_helper
def trace_info(emit_trace: bool, msg: str, **kv: Any) -> None:
    if emit_trace:
        biz.info(msg, **kv)


@log_helper
def trace_ok(emit_trace: bool, msg: str, **kv: Any) -> None:
    if emit_trace:
        biz.ok(msg, **kv)


@log_helper
def trace_warn(emit_trace: bool, msg: str, **kv: Any) -> None:
    if emit_trace:
        biz.warn(msg, **kv)
