"""Douban hotlist subscription subsystem.

Runtime entry: douban_hotlist.runtime.run_hotlist_daemon
"""

from __future__ import annotations

from importlib import import_module

__all__ = ["run_hotlist_daemon"]


def _runtime_module():
    return import_module(".runtime", __name__)


def __getattr__(name: str):
    if name == "run_hotlist_daemon":
        return _runtime_module().run_hotlist_daemon
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
