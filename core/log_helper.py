"""Mark functions that write logs on behalf of their caller.

``safe_call`` / ``safe_context`` / ``suppress`` and the small per-module ``_warn_*`` helpers log
about whoever called them. Decorate them with ``@log_helper`` and the log location column reports
that caller instead of the helper (``core.logging.callsite`` skips registered frames).

The decorator only records the function's code object and returns the function unchanged: no
wrapper, no runtime cost. This module has no dependencies, so low-level modules that must not
import ``core.logging`` at import time (``core.suppress``) can use it too.

Apply it directly to the function that runs the logging frame — under ``@contextmanager`` /
``@wraps(...)``, not on the object those decorators return.
"""

from __future__ import annotations

from types import CodeType, FunctionType
from typing import TypeVar

_F = TypeVar("_F")

_HELPER_CODES: set[CodeType] = set()


def log_helper(fn: _F) -> _F:
    if not isinstance(fn, FunctionType):
        raise TypeError(f"log_helper expects a plain Python function, got {type(fn).__name__}")
    _HELPER_CODES.add(fn.__code__)
    return fn


def is_log_helper_code(code: CodeType) -> bool:
    return code in _HELPER_CODES


__all__ = ["is_log_helper_code", "log_helper"]
