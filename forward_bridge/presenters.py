from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger, get_trace_id

from .models import ForwardDataResponse, ForwardResponse

biz = get_biz_logger(__name__)


def build_forward_response(ok: bool, message: str = "", data: Any | None = None, *, code: str | None = None) -> dict[str, Any]:
    """Stable response shape with trace_id (and optional code)."""
    trace_id = ""
    try:
        trace_id = get_trace_id()
    except (AttributeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：获取 trace_id 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )
        trace_id = ""
    base = dict(ok=bool(ok), message=str(message or ""), trace_id=trace_id)
    if code:
        base["code"] = str(code)
    if data is None:
        return ForwardResponse(**base).model_dump()
    return ForwardDataResponse(**base, data=data).model_dump()
