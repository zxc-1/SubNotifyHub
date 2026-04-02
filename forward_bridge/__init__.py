"""Forward bridge package.

This package exposes a convenience FastAPI app entrypoint.
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "app",
]


def _main_module():
    return import_module(".main", __name__)


def __getattr__(name: str):
    if name == "app":
        return _main_module().app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
