from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from datetime import datetime
from typing import Any

from core.env_utils import env_bool, env_int, env_str
from core.runtime_env import get_access_log_flag_raw, get_log_file, should_use_log_color

from . import context_filters, formatter_builders, logging_bootstrap


def _format_ts(record: logging.LogRecord, *, ms: bool) -> str:
    """Format timestamp for human+json logs.

    When LOG_TS_MS=1, include milliseconds (...). We avoid strftime from
    `time` since it doesn't support %f reliably.
    """
    dt = datetime.fromtimestamp(record.created)
    base = dt.strftime("%Y-%m-%d %H:%M:%S")
    if not ms:
        return base
    try:
        return f"{base}.{int(getattr(record, 'msecs', 0) or 0):03d}"
    except Exception:
        return base


_ANSI = {
    "reset": "\x1b[0m",
    "green": "\x1b[32m",  # 成功
    "yellow": "\x1b[33m",  # 警告
    "red": "\x1b[31m",  # 错误
    "cyan": "\x1b[36m",  # 详细/调试
    "blue": "\x1b[34m",  # 元信息
    "dim": "\x1b[2m",  # 暗淡（辅助信息）
    "bold": "\x1b[1m",  # 粗体
}

# Kind 到颜色的映射
_KIND_COLORS: dict[str, str] = {
    # 绿色：成功操作
    "ok": "green",
    "success": "green",
    "user_action": "green",
    "user": "green",
    "run": "green",
    "fetch": "green",
    # 黄色：警告信息
    "warn": "yellow",
    "skip": "yellow",
    # 红色：错误信息
    "fail": "red",
    "error": "red",
    # 青色：调试/详细信息
    "detail": "cyan",
    "debug": "cyan",
    # 蓝色：元信息
    "meta": "blue",
}

_LOGGING_DIAGNOSTICS_OWNER = "core.logging.setup.diagnostics"
_LOGGING_DIAGNOSTIC_SITES: set[str] = set()
_PLAIN_FALLBACK_FORMAT = "%(levelname)s:%(name)s:%(message)s"


def _load_color_scheme() -> dict[str, str]:
    """加载颜色方案，支持通过 LOG_COLOR_SCHEME 环境变量自定义。

    环境变量格式：kind1:color1,kind2:color2,...
    例如：LOG_COLOR_SCHEME=ok:cyan,warn:red,meta:green

    有效颜色：green, yellow, red, cyan, blue, dim

    Returns:
        合并后的颜色映射字典
    """
    # 从默认映射开始
    colors = _KIND_COLORS.copy()

    # 读取环境变量
    scheme_str = env_str("LOG_COLOR_SCHEME", "").strip()
    if not scheme_str:
        return colors

    # 有效颜色列表（排除 reset 和 bold）
    valid_colors = {"green", "yellow", "red", "cyan", "blue", "dim"}

    # 解析自定义方案
    for pair in scheme_str.split(","):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        try:
            kind, color = pair.split(":", 1)
            kind = kind.strip().lower()
            color = color.strip().lower()
            if kind and color in valid_colors:
                colors[kind] = color
        except Exception:
            # 静默忽略格式错误
            continue

    return colors


def get_kind_colors() -> dict[str, str]:
    """获取当前生效的 kind 到颜色的映射。

    此函数会考虑 LOG_COLOR_SCHEME 环境变量的自定义配置。
    """
    return _load_color_scheme()


def _wants_color() -> bool:
    """Whether to use ANSI colors in console output.

    Delegates to should_use_log_color() which handles all priority logic:
    LOG_COLOR=0 > NO_COLOR > LOG_FORCE_COLOR=1 > TTY check
    """
    return should_use_log_color()


def _env_flag(name: str, default: bool = False) -> bool:
    return env_bool(name, bool(default))


def _style() -> str:
    s = env_str("LOG_STYLE", "").strip().lower()
    return s or "pipe"


def _file_format() -> str:
    s = env_str("LOG_FILE_FORMAT", "").strip().lower()
    return s or "text"


def _clip(s: str, n: int = 220) -> str:
    if s is None:
        return ""
    t = str(s)
    t = t.replace("\n", " ").replace("\r", " ")
    if len(t) <= n:
        return t
    return t[: max(1, n - 1)] + "…"


def report_logging_diagnostic(site_key: str, exc: BaseException) -> None:
    """向 stderr 报告一次性的 logging fail-open 自诊断。"""
    site = str(site_key or "").strip() or "unknown"
    try:
        if site in _LOGGING_DIAGNOSTIC_SITES:
            return
        _LOGGING_DIAGNOSTIC_SITES.add(site)
        if len(_LOGGING_DIAGNOSTIC_SITES) > 4096:
            _LOGGING_DIAGNOSTIC_SITES.clear()
            _LOGGING_DIAGNOSTIC_SITES.add(site)
    except Exception:
        return

    stream = getattr(sys, "__stderr__", None) or sys.stderr
    detail = _clip(exc, 160)
    line = f"WARNING {_LOGGING_DIAGNOSTICS_OWNER} fail-open site={site} error={type(exc).__name__}"
    if detail:
        line = f"{line} detail={detail}"
    try:
        stream.write(line + "\n")
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
    except Exception:
        return


def _plain_fallback_formatter() -> logging.Formatter:
    """最小文本 formatter，避免 formatter 构建失败把初始化链带崩。"""
    try:
        return logging.Formatter(_PLAIN_FALLBACK_FORMAT)
    except Exception:
        return logging.Formatter()


BizTextFormatter = formatter_builders.BizTextFormatter
JsonLineFormatter = formatter_builders.JsonLineFormatter
ContextKindFilter = context_filters.ContextKindFilter
ContextTraceFilter = context_filters.ContextTraceFilter
ContextFlowFilter = context_filters.ContextFlowFilter
ContextSpanFilter = context_filters.ContextSpanFilter
AutoKVFilter = context_filters.AutoKVFilter
ContextIndentFilter = context_filters.ContextIndentFilter
MaxLevelFilter = context_filters.MaxLevelFilter
MinLevelFilter = context_filters.MinLevelFilter


def _console_formatter_builder(*, style, use_color):
    return formatter_builders.build_console_formatter(
        style=style,
        use_color=use_color,
        text_formatter_cls=BizTextFormatter,
        report_diagnostic=report_logging_diagnostic,
        fallback_factory=_plain_fallback_formatter,
    )


def _file_formatter_builder(*, style):
    return formatter_builders.build_file_formatter(
        style=style,
        file_format=_file_format(),
        text_formatter_cls=BizTextFormatter,
        json_formatter_cls=JsonLineFormatter,
        report_diagnostic=report_logging_diagnostic,
        fallback_factory=_plain_fallback_formatter,
    )


def _common_filters_attacher(handler):
    return context_filters.attach_common_filters(
        handler,
        context_kind_filter_cls=ContextKindFilter,
        context_trace_filter_cls=ContextTraceFilter,
        context_flow_filter_cls=ContextFlowFilter,
        context_span_filter_cls=ContextSpanFilter,
        context_indent_filter_cls=ContextIndentFilter,
        auto_kv_filter_cls=AutoKVFilter,
    )


def _init_logging_delegate(level_name):
    return logging_bootstrap.init_logging(
        level_name,
        logging_module=logging,
        os_module=os,
        sys_module=sys,
        env_int_func=env_int,
        get_log_file_func=get_log_file,
        get_access_log_flag_raw_func=get_access_log_flag_raw,
        style_func=_style,
        wants_color_func=_wants_color,
        console_formatter_builder=_build_console_formatter,
        file_formatter_builder=_build_file_formatter,
        attach_common_filters_func=_attach_common_filters,
        max_level_filter_cls=MaxLevelFilter,
        min_level_filter_cls=MinLevelFilter,
        report_diagnostic_func=report_logging_diagnostic,
    )


_build_console_formatter = _console_formatter_builder
_build_file_formatter = _file_formatter_builder
_attach_common_filters = _common_filters_attacher
init_logging = _init_logging_delegate


def log_run(logger: logging.Logger, message: str, **extra: Any) -> None:
    """Green action log (run/execute)."""

    def _prefix_marker(text: str, marker: str) -> str:
        try:
            s = str(text)
        except Exception:
            return text
        lead = s[: len(s) - len(s.lstrip(" \t"))]
        stripped = s.lstrip(" \t")
        markers = ("⚠️", "⚠", "❌", "✅", "▶️", "▶", "ℹ️", "ℹ", "📥", "📤")
        for m in markers:
            if stripped.startswith(m):
                rest = stripped[len(m) :].lstrip(" \t")
                return f"{lead}{marker} {rest}".rstrip()
        return f"{marker} {s}".rstrip()

    ex = {"kind": "run", **extra}
    logger.info(_prefix_marker(message, "▶️"), extra=ex)


def log_fetch(logger: logging.Logger, message: str, **extra: Any) -> None:
    """Green action log (fetch/get)."""

    def _prefix_marker(text: str, marker: str) -> str:
        try:
            s = str(text)
        except Exception:
            return text
        lead = s[: len(s) - len(s.lstrip(" \t"))]
        stripped = s.lstrip(" \t")
        markers = ("⚠️", "⚠", "❌", "✅", "▶️", "▶", "ℹ️", "ℹ", "📥", "📤")
        for m in markers:
            if stripped.startswith(m):
                rest = stripped[len(m) :].lstrip(" \t")
                return f"{lead}{marker} {rest}".rstrip()
        return f"{marker} {s}".rstrip()

    ex = {"kind": "fetch", **extra}
    logger.info(_prefix_marker(message, "📥"), extra=ex)


def log_ok(logger: logging.Logger, message: str, **extra: Any) -> None:
    """Green action log (success)."""

    def _prefix_marker(text: str, marker: str) -> str:
        try:
            s = str(text)
        except Exception:
            return text
        lead = s[: len(s) - len(s.lstrip(" \t"))]
        stripped = s.lstrip(" \t")
        markers = ("⚠️", "⚠", "❌", "✅", "▶️", "▶", "ℹ️", "ℹ", "📥", "📤")
        for m in markers:
            if stripped.startswith(m):
                rest = stripped[len(m) :].lstrip(" \t")
                return f"{lead}{marker} {rest}".rstrip()
        return f"{marker} {s}".rstrip()

    ex = {"kind": "ok", **extra}
    logger.info(_prefix_marker(message, "✅"), extra=ex)
