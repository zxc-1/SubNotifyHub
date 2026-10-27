"""A drop-in stdlib-logging adapter for "business log" style.

This project already contains lots of classic logging calls with printf-style args
and custom `extra=...` fields (step/phase, etc.). Converting every call-site to
`core.bizlog.BizLogger` DSL is time-consuming and risky.

Instead, we provide a logger adapter that:
1) Infers `record.kind` when missing (user_action/warn/fail) so the formatter can
   render / colorize consistently.
2) Adds minimal emoji prefixes (⚠️/❌) for warning/error when not present.
3) Preserves existing args and `extra` dicts (does not break `%s` formatting).

Use it by replacing:
    logger = logging.getLogger(__name__)
with:
    from core.logging import get_biz_logger_adapter
    logger = get_biz_logger_adapter(__name__)

NOTE: This does not replace the BizLogger DSL (`core.logging.bizlog`). BizLogger is still
recommended for step-based flows and grouped operations where you want automatic
summary lines and counters.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from typing import Any, Dict, Optional

from .bizlog import is_detail_enabled
from .callsite import resolve_callsite
from .logctx import get_kind

# One-shot warning keys to avoid spamming repetitive, low-signal warnings.
# This is process-local best-effort throttling (cleared on restart).
_WARN_ONCE_KEYS: set[str] = set()

# LogRecord's own attribute names: Logger.makeRecord raises KeyError when `extra` reuses one.
_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def _avoid_record_attr_clash(extra: Dict[str, Any]) -> Dict[str, Any]:
    """Rename fields that collide with LogRecord attributes (``module=`` → ``module_``), keeping the value."""

    out: Dict[str, Any] = {}
    for key, value in extra.items():
        name = str(key)
        while name in _RECORD_ATTRS or (name != key and name in extra):
            name += "_"
        out[name] = value
    return out


def _requested_stacklevel(kwargs: MutableMapping[str, Any]) -> int:
    try:
        return max(1, int(kwargs.get("stacklevel") or 1))
    except (TypeError, ValueError):
        return 1


def _ensure_extra(kwargs: MutableMapping[str, Any]) -> Dict[str, Any]:
    extra = kwargs.get("extra")
    if isinstance(extra, dict):
        return extra
    if extra is None:
        extra = {}
        kwargs["extra"] = extra
        return extra
    # Unexpected type: drop it (avoid crashes).
    kwargs["extra"] = {}
    return kwargs["extra"]


def _prefix_if_needed(msg: Any, prefix: str) -> Any:
    """Best-effort emoji prefix / normalization.

    - If message already starts with a biz emoji, normalize it to the desired prefix.
    - Otherwise prefix it.
    """
    try:
        s = str(msg)
    except Exception:
        return msg
    lead = s[: len(s) - len(s.lstrip(" \t"))]
    stripped = s.lstrip(" \t")
    markers = ("⚠️", "⚠", "❌", "✅", "▶️", "▶", "ℹ️", "ℹ")
    for m in markers:
        if stripped.startswith(m):
            rest = stripped[len(m) :].lstrip(" \t")
            return f"{lead}{prefix.strip()} {rest}"
    return f"{prefix}{s}"


class BizLoggerAdapter(logging.LoggerAdapter):
    """A LoggerAdapter that injects business-log semantics."""

    def process(self, msg: Any, kwargs: MutableMapping[str, Any]) -> tuple[Any, MutableMapping[str, Any]]:
        """Merge adapter-level and call-site fields instead of dropping the call site's.

        stdlib ``LoggerAdapter.process`` (Python 3.12) replaces ``kwargs["extra"]`` with ``self.extra``,
        which silently discarded every ``provider=`` / ``reason=`` / ``extra={...}`` passed at call sites.
        Call-site fields win over adapter-level ones (same as 3.13's ``merge_extra=True``). Running the
        kwargs move here also covers the levels this class does not override (debug/critical/log).
        """

        self._move_custom_kwargs_to_extra(kwargs)
        call_extra = kwargs.get("extra")
        merged = {**(self.extra or {}), **(call_extra if isinstance(call_extra, dict) else {})}
        extra = _avoid_record_attr_clash(merged)
        # Report the business call site, not this adapter's (or a @log_helper's) frames. A caller's own
        # stacklevel keeps stdlib meaning ("N-1 more frames up from where I called"), so it is added on top.
        stacklevel, callsite_module = resolve_callsite(sys._getframe(1), _requested_stacklevel(kwargs) - 1)
        if callsite_module:
            extra["_callsite_module"] = callsite_module
        kwargs["extra"] = extra
        kwargs["stacklevel"] = stacklevel
        return msg, kwargs

    def _move_custom_kwargs_to_extra(self, kwargs: MutableMapping[str, Any]) -> None:
        """Move non-stdlib logging kwargs into `extra`.

        Stdlib logging only accepts a small set of keyword args (exc_info,
        stack_info, stacklevel, extra). A lot of call-sites in this project
        pass business fields like trace_id/user_id/... as keyword args.

        If we pass those through, stdlib will raise:
            TypeError: Logger._log() got an unexpected keyword argument ...

        So we normalize them into `extra` to preserve information without
        breaking logging.
        """

        if not kwargs:
            return
        extra = _ensure_extra(kwargs)
        standard_kwargs = {"exc_info", "stack_info", "stacklevel", "extra"}
        for key in list(kwargs.keys()):
            if key not in standard_kwargs:
                extra[key] = kwargs.pop(key)

        # Add Chinese aliases for common KV fields.

    def _guard_positional_args(self, msg: Any, args: tuple[Any, ...], kwargs: Dict[str, Any]) -> tuple[Any, tuple[Any, ...]]:
        """Prevent accidental stdlib-logging `%` formatting crashes.

        If a caller passes positional `args`, the stdlib logger will attempt:

            msg % args

        That is correct for classic printf-style logging, but it will raise
        TypeError when msg has no placeholders (a common mistake), which hides
        the original exception.

        Strategy:
        - If msg is a string and appears to use printf placeholders (`%`), keep args.
        - Otherwise, move the args into `extra['args_raw']` and clear args.
        """
        if not args:
            return msg, args

        try:
            s = msg if isinstance(msg, str) else str(msg)
        except Exception:
            s = ""

        if isinstance(msg, str) and "%" in s:
            # Caller likely intends printf formatting.
            return msg, args

        extra = _ensure_extra(kwargs)
        # Preserve any existing args_raw (append)
        existing = extra.get("args_raw")
        if existing is None:
            extra["args_raw"] = list(args)
        else:
            try:
                extra["args_raw"] = list(existing) + list(args)
            except Exception:
                extra["args_raw"] = list(args)
        return msg, ()

    def _coerce_exc(self, kwargs: Dict[str, Any]) -> None:
        """Support BizLogger-style `exc=` kwargs.

        We convert `exc` (exception instance) into a stdlib-compatible
        `exc_info` tuple so traceback is preserved.
        """
        if not kwargs:
            return
        exc = kwargs.pop("exc", None)
        if exc is None:
            return
        try:
            if isinstance(exc, BaseException):
                kwargs["exc_info"] = (type(exc), exc, exc.__traceback__)
            else:
                kwargs["exc_info"] = exc
        except Exception:
            kwargs["exc_info"] = True

    def _inject_kind(self, kwargs: Dict[str, Any], *, default_kind: str) -> None:
        extra = _ensure_extra(kwargs)
        # Do not override explicit kind.
        if "kind" not in extra or not extra.get("kind"):
            # Only treat logs as "business" when context kind indicates user flow.
            if (get_kind() or "").lower() == "user":
                extra["kind"] = default_kind

    # ---- overrides ----
    def info(self, msg: Any, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        self._inject_kind(kwargs, default_kind="user_action")
        self._coerce_exc(kwargs)
        msg, args2 = self._guard_positional_args(msg, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().info(msg, *args2, **kwargs)

    def ok(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        """Success marker (✅ ...) compatible with BizLogger-style call-sites."""
        self._inject_kind(kwargs, default_kind="ok")
        self._coerce_exc(kwargs)
        msg2 = _prefix_if_needed(msg, "✅ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().info(msg2, *args2, **kwargs)

    def run(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        """Run marker (▶️ ...) compatible with BizLogger-style call-sites."""
        self._inject_kind(kwargs, default_kind="run")
        self._coerce_exc(kwargs)
        msg2 = _prefix_if_needed(msg, "▶️ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().info(msg2, *args2, **kwargs)

    def fetch(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        """Fetch marker (ℹ️ ...) compatible with BizLogger-style call-sites."""
        self._inject_kind(kwargs, default_kind="fetch")
        self._coerce_exc(kwargs)
        msg2 = _prefix_if_needed(msg, "ℹ️ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().info(msg2, *args2, **kwargs)

    def detail(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        """Detail log line (debug; gated by BIZ_DETAIL).

        Spec: when BIZ_DETAIL is disabled, this method MUST be silent.
        """
        if not is_detail_enabled():
            return None
        self._inject_kind(kwargs, default_kind="detail")
        self._coerce_exc(kwargs)
        msg, args2 = self._guard_positional_args(msg, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().info(msg, *args2, **kwargs)

    def warning(self, msg: Any, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        self._inject_kind(kwargs, default_kind="warn")
        msg2 = _prefix_if_needed(msg, "⚠️ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().warning(msg2, *args2, **kwargs)

    # ---- BizLogger-compatible aliases ----

    def warn(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        """Alias for warning() to match BizLogger API."""
        return self.warning(msg, *args, **kwargs)

    def warn_once(self, msg: Any, *args: Any, key: Optional[str] = None, **kwargs: Any) -> None:
        """Emit a warning at most once per-process for a given key.

        Use this for "suppressed" / defensive exception handlers where we still
        want observability, but do not want to spam logs in hot paths.

        Args:
            msg: warning message.
            key: stable de-dup key. If not provided, derived from logger name + msg.
        """
        try:
            k = str(key or f"{self.logger.name}|{msg}")
            if k in _WARN_ONCE_KEYS:
                return None
            _WARN_ONCE_KEYS.add(k)
            # best-effort size cap
            if len(_WARN_ONCE_KEYS) > 4096:
                _WARN_ONCE_KEYS.clear()
        except Exception:
            # If de-dup bookkeeping fails, still emit the warning.
            return self.warning(msg, *args, **kwargs)
        return self.warning(msg, *args, **kwargs)

    def error(self, msg: Any, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        self._inject_kind(kwargs, default_kind="fail")
        msg2 = _prefix_if_needed(msg, "❌ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().error(msg2, *args2, **kwargs)

    def exception(self, msg: Any, *args: Any, exc_info: Any = True, **kwargs: Any) -> None:  # type: ignore[override]
        # exception() is always error-level + traceback.
        self._inject_kind(kwargs, default_kind="fail")
        msg2 = _prefix_if_needed(msg, "❌ ")
        # Defensive: avoid TypeError if caller passes exc_info via **kwargs.
        if "exc_info" in kwargs:
            exc_info = kwargs.pop("exc_info")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().exception(msg2, *args2, exc_info=exc_info, **kwargs)

    def fail(self, msg: Any, *args: Any, exc: Optional[BaseException] = None, **kwargs: Any) -> None:
        """Alias for error() to match BizLogger API."""
        self._inject_kind(kwargs, default_kind="fail")
        if exc is not None:
            kwargs["exc"] = exc
        self._coerce_exc(kwargs)
        msg2 = _prefix_if_needed(msg, "❌ ")
        msg2, args2 = self._guard_positional_args(msg2, args, kwargs)
        self._move_custom_kwargs_to_extra(kwargs)
        return super().error(msg2, *args2, **kwargs)


def get_biz_logger_adapter(name: str, *, extra: Optional[Dict[str, Any]] = None) -> BizLoggerAdapter:
    """Get a logger that behaves like stdlib logging but renders like business logs."""
    base = logging.getLogger(name)
    return BizLoggerAdapter(base, extra or {})
