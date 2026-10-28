"""Call-site resolution: make LogRecord file/func/line point at the code that logged.

stdlib ``Logger.findCaller`` only skips frames in ``logging/__init__.py``, so records emitted through
this package's wrappers reported the wrapper itself (``warning:247`` / ``_emit:292``), and records
written by business helpers that log on behalf of their caller (``safe_call``, ``suppress``,
``_warn_bootstrap`` ...) reported the helper.

``resolve_callsite`` walks outward and skips frames of this package, of ``contextlib`` (drives
``BizLogger.group`` / ``safe_context``) and of functions marked ``@log_helper``. It returns the
``stacklevel`` to hand to stdlib plus, when a ``@log_helper`` frame was skipped, the module of the
frame it landed on: the logger name then belongs to the helper (``core.exceptions.safe_call``), so
the location column shows the caller's module to stay ``module:func:line`` of a single file.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import os
from types import CodeType, FrameType

from core.log_helper import is_log_helper_code

# Same normalization stdlib uses for its own "internal frame" test (logging._srcfile).
_STDLIB_LOGGING_FILE = os.path.normcase(logging.addLevelName.__code__.co_filename)
_CONTEXTLIB_FILE = contextlib.contextmanager.__code__.co_filename


def _is_stdlib_internal(filename: str) -> bool:
    # Mirrors logging._is_internal_frame: these frames are skipped without consuming stacklevel.
    return os.path.normcase(filename) == _STDLIB_LOGGING_FILE or ("importlib" in filename and "_bootstrap" in filename)


def _is_wrapper(code: CodeType) -> bool:
    filename = code.co_filename
    return os.path.dirname(filename) == _PACKAGE_DIR or filename == _CONTEXTLIB_FILE or is_log_helper_code(code)


@functools.lru_cache(maxsize=4096)
def _in_project(filename: str) -> bool:
    if not filename or filename.startswith("<"):
        return False
    path = os.path.normcase(os.path.abspath(filename))
    return path.startswith(_PROJECT_PREFIX) and "site-packages" not in path


def _walk_out(frame: FrameType, levels: int) -> tuple[FrameType, int]:
    """Move ``levels`` non-internal frames further out; like stdlib, stop at the outermost frame."""

    moved = 0
    while moved < levels:
        nxt = frame.f_back
        while nxt is not None and _is_stdlib_internal(nxt.f_code.co_filename):
            nxt = nxt.f_back
        if nxt is None:
            break
        frame, moved = nxt, moved + 1
    return frame, moved


def _land(frame: FrameType | None) -> tuple[int, FrameType | None, bool]:
    """``(level, landing_frame, skipped_helper)``: first business frame outward from ``frame``."""

    level, skipped_helper = 0, False
    fallback: tuple[int, FrameType] | None = None
    while frame is not None:
        code = frame.f_code
        if _is_stdlib_internal(code.co_filename):
            frame = frame.f_back
            continue
        level += 1
        if not _is_wrapper(code):
            # Leaving the project right after a helper (asyncio task root, framework callback):
            # keep the location on the outermost project wrapper instead of third-party code.
            if skipped_helper and fallback is not None and not _in_project(code.co_filename):
                return fallback[0], fallback[1], True
            return level, frame, skipped_helper
        skipped_helper = skipped_helper or is_log_helper_code(code)
        if _in_project(code.co_filename):
            fallback = (level, frame)
        frame = frame.f_back
    if fallback is None:
        return max(level, 1), None, skipped_helper
    return fallback[0], fallback[1], skipped_helper


def resolve_callsite(frame: FrameType | None, extra_levels: int = 0) -> tuple[int, str | None]:
    """``(stacklevel, callsite_module)`` for a record logged from ``frame`` outward.

    ``frame`` must be the innermost wrapper frame still on the stack when stdlib runs ``findCaller``;
    stdlib-internal frames are skipped uncounted, exactly like ``findCaller``. ``extra_levels`` is a
    caller-supplied ``stacklevel - 1`` (stdlib meaning, counted from the business frame).
    ``callsite_module`` is set only when a ``@log_helper`` frame was skipped.
    """

    level, landing, skipped_helper = _land(frame)
    if landing is None:
        return level, None
    landing, moved = _walk_out(landing, max(0, extra_levels))
    module = landing.f_globals.get("__name__") if skipped_helper else None
    return level + moved, module if isinstance(module, str) else None


# Taken from a code object (not __file__) so it is spelled exactly like the frames we compare against.
_PACKAGE_DIR = os.path.dirname(resolve_callsite.__code__.co_filename)
_PROJECT_PREFIX = os.path.normcase(os.path.abspath(os.path.join(_PACKAGE_DIR, os.pardir, os.pardir))) + os.sep

__all__ = ["resolve_callsite"]
