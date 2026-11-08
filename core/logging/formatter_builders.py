from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from core.env_utils import env_bool, env_str
from core.secret_mask import redact_secrets_in_text

from .logctx import (
    get_kind,
    get_parent_span_id,
    get_phase,
    get_req_method,
    get_req_path,
    get_span_id,
    get_step,
    get_trace_id,
)


def _format_ts(record: logging.LogRecord, *, ms: bool) -> str:
    """Format timestamp for human+json logs."""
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
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "red": "\x1b[31m",
    "cyan": "\x1b[36m",
    "blue": "\x1b[34m",
    "dim": "\x1b[2m",
    "bold": "\x1b[1m",
}

_KIND_COLORS: dict[str, str] = {
    "ok": "green",
    "success": "green",
    "user_action": "green",
    "user": "green",
    "run": "green",
    "fetch": "green",
    "warn": "yellow",
    "skip": "yellow",
    "fail": "red",
    "error": "red",
    "detail": "cyan",
    "debug": "cyan",
    "meta": "blue",
}


def _load_color_scheme() -> dict[str, str]:
    colors = _KIND_COLORS.copy()
    scheme_str = env_str("LOG_COLOR_SCHEME", "").strip()
    if not scheme_str:
        return colors

    valid_colors = {"green", "yellow", "red", "cyan", "blue", "dim"}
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
            continue

    return colors


def get_kind_colors() -> dict[str, str]:
    return _load_color_scheme()


def _env_flag(name: str, default: bool = False) -> bool:
    return env_bool(name, bool(default))


def _clip(value: str, n: int = 220) -> str:
    if value is None:
        return ""
    text = str(value)
    text = text.replace("\n", " ").replace("\r", " ")
    if len(text) <= n:
        return text
    return text[: max(1, n - 1)] + "…"


def _format_kv(kv: Optional[Dict[str, Any]]) -> str:
    if not isinstance(kv, dict) or not kv:
        return ""

    parts = []
    for key in sorted(kv.keys(), key=lambda item: str(item)):
        try:
            value = kv.get(key)
        except Exception:
            continue
        if value is None:
            continue
        if isinstance(value, (dict, list, tuple)):
            # Field values may hold exceptions/Paths; render them via str() instead of losing the line in handleError.
            rendered = _clip(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))
        else:
            rendered = _clip(value)
        parts.append(f"{key}={rendered}")
    return " ".join(parts)


class BizTextFormatter(logging.Formatter):
    """Human-friendly business log formatter."""

    def __init__(self, *, style: str, use_color: bool) -> None:
        super().__init__()
        self.style = (style or "pipe").lower()
        self.use_color = bool(use_color)
        self.show_trace = _env_flag("LOG_SHOW_TRACE", False)
        self.show_req = _env_flag("LOG_SHOW_REQ", False)
        self.fixed_cols = _env_flag("LOG_PIPE_FIXED_COLS", False)
        self.ts_ms = _env_flag("LOG_TS_MS", False)

    def _colorize(self, record: logging.LogRecord, text: str) -> str:
        if not self.use_color:
            return text

        kind = str(getattr(record, "kind", "") or "").lower()
        color_name = ""
        if record.levelno >= logging.ERROR:
            color_name = "red"
        elif record.levelno >= logging.WARNING:
            color_name = "yellow"
        else:
            colors = get_kind_colors()
            if kind in colors:
                color_name = colors[kind]

        if not color_name:
            return text

        color = _ANSI.get(color_name, "")
        if not color:
            return text
        return f"{color}{text}{_ANSI['reset']}"

    def _colorize_field(self, field: str, color: str) -> str:
        if not self.use_color:
            return field
        ansi_code = _ANSI.get(color, "")
        if not ansi_code:
            return field
        return f"{ansi_code}{field}{_ANSI['reset']}"

    def _format_exc(self, record: logging.LogRecord, *, indent: int) -> str:
        if not record.exc_info:
            return ""
        try:
            exc_txt = self.formatException(record.exc_info)
        except Exception:
            return ""
        if not exc_txt:
            return ""
        pad = "  " * max(0, int(indent or 0))
        lines = [pad + line if line else line for line in str(exc_txt).splitlines()]
        exc_output = "\n" + "\n".join(lines)
        if self.use_color:
            return f"{_ANSI['red']}{exc_output}{_ANSI['reset']}"
        return exc_output

    def format(self, record: logging.LogRecord) -> str:
        # 兜底：消息、字段、异常堆栈里带密钥的 URL（如 httpx 异常里的请求地址）都在最终输出上脱敏
        return redact_secrets_in_text(self._format_line(record))

    def _format_line(self, record: logging.LogRecord) -> str:  # noqa: C901
        ts = _format_ts(record, ms=self.ts_ms)
        lvl = record.levelname
        # A @log_helper was skipped: func/line belong to the caller, so show the caller's module too.
        loc = f"{getattr(record, '_callsite_module', None) or record.name}:{record.funcName}:{record.lineno}"
        indent = 0
        try:
            indent = int(getattr(record, "indent", 0) or 0)
        except Exception:
            indent = 0
        msg = record.getMessage()
        if indent > 0:
            msg = ("  " * indent) + msg

        kv = getattr(record, "kv", None)
        kv_str = _format_kv(kv if isinstance(kv, dict) else None)

        phase = str(getattr(record, "phase", "") or "").strip() or "-"
        step = str(getattr(record, "step", "") or "").strip() or "-"
        flow = f"{phase}/{step}" if (self.fixed_cols or phase != "-" or step != "-") else ""

        tid = str(getattr(record, "trace_id", "") or "").strip() or "-"
        req = ""
        req_method = str(getattr(record, "req_method", "") or "").strip() or "-"
        req_path = str(getattr(record, "req_path", "") or "").strip() or "-"
        if self.fixed_cols or self.show_req:
            req = f"{req_method} {req_path}" if (req_method != "-" or req_path != "-") else "-"

        if self.style == "classic":
            base = f"{ts} [{lvl}] {loc}: {msg}"
            if self.show_trace and tid not in {"-", ""}:
                base = f"{ts} [{lvl}] [{tid}] {loc}: {msg}"
            if req:
                base = f"{base} [{req}]"
            if flow:
                base = f"{base} [{flow}]"
            if kv_str:
                base = f"{base} | {kv_str}"
            base = self._colorize(record, base)
            base += self._format_exc(record, indent=indent)
            return base

        cols = [ts, lvl]
        if self.fixed_cols:
            cols.extend([tid, req or "-", flow or "-", loc])
        else:
            if self.show_trace and tid not in {"-", ""}:
                cols.append(tid)
            if req:
                cols.append(req)
            if flow:
                cols.append(flow)
            cols.append(loc)

        if self.use_color:
            cols[1] = self._colorize_field(cols[1], "dim")
            if self.fixed_cols and len(cols) >= 5:
                if cols[2] not in {"-", ""}:
                    cols[2] = self._colorize_field(cols[2], "dim")
                if cols[3] not in {"-", ""}:
                    cols[3] = self._colorize_field(cols[3], "dim")
                if cols[4] not in {"-", ""}:
                    cols[4] = self._colorize_field(cols[4], "dim")

        base = " | ".join(cols) + f" | {self._colorize(record, msg)}"
        if kv_str:
            base = f"{base} | {kv_str}"
        base += self._format_exc(record, indent=indent)
        return base


class JsonLineFormatter(logging.Formatter):
    """One-line JSON log formatter for files/collectors."""

    def _indent(self, record: logging.LogRecord) -> int:
        try:
            return int(getattr(record, "indent", 0) or 0)
        except Exception:
            return 0

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "ts": _format_ts(record, ms=_env_flag("LOG_TS_MS", False)),
            "level": record.levelname,
            "logger": record.name,
            "func": record.funcName,
            "line": record.lineno,
            "message": str(getattr(record, "__biz_raw_message__", "") or record.getMessage()),
            "kind": str(getattr(record, "kind", "") or get_kind() or ""),
            "phase": str(getattr(record, "phase", "") or get_phase() or ""),
            "step": str(getattr(record, "step", "") or get_step() or ""),
            "req_method": str(getattr(record, "req_method", "") or get_req_method() or ""),
            "req_path": str(getattr(record, "req_path", "") or get_req_path() or ""),
            "trace_id": str(getattr(record, "trace_id", "") or get_trace_id() or ""),
            "indent": self._indent(record),
            "span_id": str(getattr(record, "span_id", "") or get_span_id() or ""),
            "parent_span_id": str(getattr(record, "parent_span_id", "") or get_parent_span_id() or ""),
        }
        callsite_module = getattr(record, "_callsite_module", None)
        if callsite_module:
            payload["callsite_module"] = str(callsite_module)
        kv = getattr(record, "kv", None)
        if isinstance(kv, dict) and kv:
            payload["kv"] = kv
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return redact_secrets_in_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str))


def build_console_formatter(
    *,
    style: str,
    use_color: bool,
    text_formatter_cls: Any,
    report_diagnostic: Any,
    fallback_factory: Any,
) -> logging.Formatter:
    try:
        return text_formatter_cls(style=style, use_color=use_color)
    except Exception as exc:
        report_diagnostic("console.formatter", exc)
        return fallback_factory()


def build_file_formatter(
    *,
    style: str,
    file_format: str,
    text_formatter_cls: Any,
    json_formatter_cls: Any,
    report_diagnostic: Any,
    fallback_factory: Any,
) -> logging.Formatter:
    try:
        if file_format == "json":
            return json_formatter_cls()
        return text_formatter_cls(style=style, use_color=False)
    except Exception as exc:
        report_diagnostic(f"file.formatter.{file_format or 'text'}", exc)
        return fallback_factory()
