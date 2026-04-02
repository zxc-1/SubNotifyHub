from __future__ import annotations

from importlib import import_module

__all__ = ["ExecutorManager"]


def _manager_module():
    return import_module(".manager", __name__)


def __getattr__(name: str):
    if name == "ExecutorManager":
        return _manager_module().ExecutorManager
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
