from __future__ import annotations

import logging
from typing import Callable

from .logctx import (
    get_indent,
    get_kind,
    get_parent_span_id,
    get_phase,
    get_req_method,
    get_req_path,
    get_span_id,
    get_step,
    get_trace_id,
)


class ContextKindFilter(logging.Filter):
    """Inject request/task context kind into records."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx_kind = str(get_kind() or "")
        if ctx_kind.lower() == "user":
            record.kind = "user"
        elif not hasattr(record, "kind"):
            record.kind = ""
        return True


class ContextTraceFilter(logging.Filter):
    """Inject trace_id into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        trace_id = str(get_trace_id() or "-")
        if not hasattr(record, "trace_id"):
            record.trace_id = trace_id
        elif not getattr(record, "trace_id", ""):
            record.trace_id = trace_id
        return True


class ContextFlowFilter(logging.Filter):
    """Inject step/phase + request method/path into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        step = getattr(record, "step", "") or get_step() or "-"
        phase = getattr(record, "phase", "") or get_phase() or "-"
        if not hasattr(record, "step") or not getattr(record, "step", ""):
            record.step = step
        if not hasattr(record, "phase") or not getattr(record, "phase", ""):
            record.phase = phase

        req_method = getattr(record, "req_method", "") or get_req_method() or "-"
        req_path = getattr(record, "req_path", "") or get_req_path() or "-"
        if not hasattr(record, "req_method") or not getattr(record, "req_method", ""):
            record.req_method = req_method
        if not hasattr(record, "req_path") or not getattr(record, "req_path", ""):
            record.req_path = req_path
        return True


class ContextSpanFilter(logging.Filter):
    """Inject span ids into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        span_id = str(get_span_id() or "")
        parent_span_id = str(get_parent_span_id() or "")
        if not hasattr(record, "span_id") or not getattr(record, "span_id", ""):
            record.span_id = span_id
        if not hasattr(record, "parent_span_id") or not getattr(record, "parent_span_id", ""):
            record.parent_span_id = parent_span_id
        return True


class AutoKVFilter(logging.Filter):
    """Merge non-standard LogRecord attributes into record.kv for display."""

    _STD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())
    _RESERVED = {
        "kv",
        "kind",
        "__biz_raw_message__",
        "trace_id",
        "req_method",
        "req_path",
        "phase",
        "step",
        "indent",
        "span_id",
        "parent_span_id",
        "asctime",
    }

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            kv = getattr(record, "kv", None)
            if not isinstance(kv, dict):
                kv = {}
                record.kv = kv

            for key, value in list(record.__dict__.items()):
                if key in self._STD or key in self._RESERVED:
                    continue
                if key.startswith("_") or value is None:
                    continue
                if key not in kv:
                    kv[key] = value
        except Exception:
            return True
        return True


class ContextIndentFilter(logging.Filter):
    """Inject business indentation level into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "indent") or getattr(record, "indent", None) is None:
            record.__dict__["indent"] = get_indent()
        else:
            try:
                if int(getattr(record, "indent", 0) or 0) == 0:
                    record.__dict__["indent"] = get_indent()
            except Exception:
                record.__dict__["indent"] = get_indent()
        return True


class MaxLevelFilter(logging.Filter):
    """Allow records strictly below max_level."""

    def __init__(self, max_level: int) -> None:
        super().__init__()
        self.max_level = int(max_level)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return int(record.levelno) < self.max_level
        except Exception:
            return True


class MinLevelFilter(logging.Filter):
    """Allow records at/above min_level."""

    def __init__(self, min_level: int) -> None:
        super().__init__()
        self.min_level = int(min_level)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return int(record.levelno) >= self.min_level
        except Exception:
            return True


def attach_common_filters(
    handler: logging.Handler,
    *,
    context_kind_filter_cls: Callable[[], logging.Filter] = ContextKindFilter,
    context_trace_filter_cls: Callable[[], logging.Filter] = ContextTraceFilter,
    context_flow_filter_cls: Callable[[], logging.Filter] = ContextFlowFilter,
    context_span_filter_cls: Callable[[], logging.Filter] = ContextSpanFilter,
    context_indent_filter_cls: Callable[[], logging.Filter] = ContextIndentFilter,
    auto_kv_filter_cls: Callable[[], logging.Filter] = AutoKVFilter,
) -> None:
    """Attach the standard business filters to a handler."""
    handler.addFilter(context_kind_filter_cls())
    handler.addFilter(context_trace_filter_cls())
    handler.addFilter(context_flow_filter_cls())
    handler.addFilter(context_span_filter_cls())
    handler.addFilter(context_indent_filter_cls())
    handler.addFilter(auto_kv_filter_cls())
