"""Logging submodule - unified logging infrastructure.

This module provides a unified interface for business logging, including:
- BizLogger: A DSL wrapper for step-based, grouped business logs
- BizLoggerAdapter: A stdlib-compatible adapter for existing logging calls
- Logging setup utilities: init_logging, log_ok, log_run
- Log context management: trace_id, span_id, phase, step, etc.

Usage:
    from core.logging import BizLogger, get_biz_logger
    from core.logging import get_biz_logger_adapter
    from core.logging import init_logging, log_ok, log_run
    from core.logging import get_trace_id, set_trace_id, logctx
"""

from __future__ import annotations

import logging
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import best_effort as _best_effort
    from . import bizlog as _bizlog
    from . import bizlogger_adapter as _bizlogger_adapter
    from . import logctx as _logctx
    from . import logging_setup as _logging_setup

    best_effort_log = _best_effort.best_effort_log
    BizLogger = _bizlog.BizLogger
    _should_log_item = _bizlog._should_log_item
    _stack_var = _bizlog._stack_var
    _throttle_map = _bizlog._throttle_map
    _top = _bizlog._top
    get_biz_logger = _bizlog.get_biz_logger
    is_detail_enabled = _bizlog.is_detail_enabled
    BizLoggerAdapter = _bizlogger_adapter.BizLoggerAdapter
    get_biz_logger_adapter = _bizlogger_adapter.get_biz_logger_adapter
    get_indent = _logctx.get_indent
    get_kind = _logctx.get_kind
    get_parent_span_id = _logctx.get_parent_span_id
    get_phase = _logctx.get_phase
    get_req_method = _logctx.get_req_method
    get_req_path = _logctx.get_req_path
    get_span_id = _logctx.get_span_id
    get_step = _logctx.get_step
    get_trace_id = _logctx.get_trace_id
    inc_indent = _logctx.inc_indent
    is_user_path = _logctx.is_user_path
    set_indent = _logctx.set_indent
    set_kind = _logctx.set_kind
    set_phase = _logctx.set_phase
    set_request = _logctx.set_request
    set_span = _logctx.set_span
    set_step = _logctx.set_step
    set_trace_id = _logctx.set_trace_id
    _ANSI = _logging_setup._ANSI
    _KIND_COLORS = _logging_setup._KIND_COLORS
    AutoKVFilter = _logging_setup.AutoKVFilter
    BizTextFormatter = _logging_setup.BizTextFormatter
    ContextFlowFilter = _logging_setup.ContextFlowFilter
    ContextIndentFilter = _logging_setup.ContextIndentFilter
    ContextKindFilter = _logging_setup.ContextKindFilter
    ContextSpanFilter = _logging_setup.ContextSpanFilter
    ContextTraceFilter = _logging_setup.ContextTraceFilter
    JsonLineFormatter = _logging_setup.JsonLineFormatter
    _style = _logging_setup._style
    get_kind_colors = _logging_setup.get_kind_colors
    init_logging = _logging_setup.init_logging
    log_fetch = _logging_setup.log_fetch
    log_ok = _logging_setup.log_ok
    log_run = _logging_setup.log_run

# Alias for convenience
logctx = None  # Module-level marker, actual functions are exported above


def get_logger(name: str | None = None) -> logging.Logger:
    """Return a standard library logger.

    Most modules in this repository prefer :func:`get_biz_logger_adapter` to
    enrich logs with business fields (kind/step/phase/trace_id...). However,
    some integrations still rely on a classic ``logging.getLogger`` call.

    Keeping this helper preserves backward compatibility and avoids startup
    failures when legacy modules import ``get_logger`` from ``core.logging``.
    """

    return logging.getLogger(name)


# Best-effort logging helper

__all__ = [
    # bizlog
    "BizLogger",
    "get_biz_logger",
    "is_detail_enabled",
    "_throttle_map",
    "_should_log_item",
    "_top",
    "_stack_var",
    # bizlogger_adapter
    "BizLoggerAdapter",
    "get_biz_logger_adapter",
    "get_logger",
    # logging_setup
    "init_logging",
    "log_ok",
    "log_run",
    "log_fetch",
    "BizTextFormatter",
    "JsonLineFormatter",
    "get_kind_colors",
    "AutoKVFilter",
    "ContextKindFilter",
    "ContextTraceFilter",
    "ContextFlowFilter",
    "ContextSpanFilter",
    "ContextIndentFilter",
    "_ANSI",
    "_KIND_COLORS",
    "_style",
    # logctx
    "get_kind",
    "set_kind",
    "get_trace_id",
    "set_trace_id",
    "get_step",
    "set_step",
    "get_phase",
    "set_phase",
    "get_req_path",
    "get_req_method",
    "set_request",
    "get_span_id",
    "get_parent_span_id",
    "set_span",
    "get_indent",
    "set_indent",
    "inc_indent",
    "is_user_path",
    "best_effort_log",
]

_EXPORT_MAP = {
    "BizLogger": ".bizlog",
    "get_biz_logger": ".bizlog",
    "is_detail_enabled": ".bizlog",
    "_throttle_map": ".bizlog",
    "_should_log_item": ".bizlog",
    "_top": ".bizlog",
    "_stack_var": ".bizlog",
    "BizLoggerAdapter": ".bizlogger_adapter",
    "get_biz_logger_adapter": ".bizlogger_adapter",
    "init_logging": ".logging_setup",
    "log_ok": ".logging_setup",
    "log_run": ".logging_setup",
    "log_fetch": ".logging_setup",
    "BizTextFormatter": ".logging_setup",
    "JsonLineFormatter": ".logging_setup",
    "get_kind_colors": ".logging_setup",
    "AutoKVFilter": ".logging_setup",
    "ContextKindFilter": ".logging_setup",
    "ContextTraceFilter": ".logging_setup",
    "ContextFlowFilter": ".logging_setup",
    "ContextSpanFilter": ".logging_setup",
    "ContextIndentFilter": ".logging_setup",
    "_ANSI": ".logging_setup",
    "_KIND_COLORS": ".logging_setup",
    "_style": ".logging_setup",
    "get_kind": ".logctx",
    "set_kind": ".logctx",
    "get_trace_id": ".logctx",
    "set_trace_id": ".logctx",
    "get_step": ".logctx",
    "set_step": ".logctx",
    "get_phase": ".logctx",
    "set_phase": ".logctx",
    "get_req_path": ".logctx",
    "get_req_method": ".logctx",
    "set_request": ".logctx",
    "get_span_id": ".logctx",
    "get_parent_span_id": ".logctx",
    "set_span": ".logctx",
    "get_indent": ".logctx",
    "set_indent": ".logctx",
    "inc_indent": ".logctx",
    "is_user_path": ".logctx",
    "best_effort_log": ".best_effort",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in _EXPORT_MAP:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__) | {"logctx"})
