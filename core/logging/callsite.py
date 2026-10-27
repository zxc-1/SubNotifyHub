"""Call-site resolution: make LogRecord file/func/line point at the code that logged.

stdlib ``Logger.findCaller`` only skips frames that live in ``logging/__init__.py``, so every record
emitted through this package's wrappers (``BizLoggerAdapter.warning``, ``BizLogger._emit``, ...)
reported the wrapper itself as its location, e.g. ``warning:247`` / ``_emit:292``.

``caller_stacklevel`` returns the ``stacklevel`` to pass to stdlib so the first frame outside
``core/logging`` (and ``contextlib``, which drives ``BizLogger.group``) is reported instead.
"""

from __future__ import annotations

import contextlib
import logging
import os
from types import FrameType

# Same normalization stdlib uses for its own "internal frame" test (logging._srcfile).
_STDLIB_LOGGING_FILE = os.path.normcase(logging.addLevelName.__code__.co_filename)
_CONTEXTLIB_FILE = contextlib.contextmanager.__code__.co_filename


def _is_stdlib_internal(filename: str) -> bool:
    # Mirrors logging._is_internal_frame: these frames are skipped without consuming stacklevel.
    return os.path.normcase(filename) == _STDLIB_LOGGING_FILE or ("importlib" in filename and "_bootstrap" in filename)


def _is_wrapper(filename: str) -> bool:
    return os.path.dirname(filename) == _PACKAGE_DIR or filename == _CONTEXTLIB_FILE


def caller_stacklevel(frame: FrameType | None) -> int:
    """``stacklevel`` that skips this package's wrapper frames, counted outward from ``frame``.

    ``frame`` must be the innermost wrapper frame that will still be on the stack when stdlib
    runs ``findCaller``. Stdlib-internal frames are skipped uncounted, exactly like ``findCaller``.
    """

    wrappers = 0
    while frame is not None:
        filename = frame.f_code.co_filename
        if not _is_stdlib_internal(filename):
            if not _is_wrapper(filename):
                break
            wrappers += 1
        frame = frame.f_back
    return wrappers + 1


# Taken from a code object (not __file__) so it is spelled exactly like the frames we compare against.
_PACKAGE_DIR = os.path.dirname(caller_stacklevel.__code__.co_filename)

__all__ = ["caller_stacklevel"]
