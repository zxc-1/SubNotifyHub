from __future__ import annotations

from importlib import import_module

__all__ = ["checkin_all_accounts"]


def _checkin_runner_module():
    return import_module(".checkin_runner", __name__)


def __getattr__(name: str):
    if name == "checkin_all_accounts":
        return _checkin_runner_module().checkin_all_accounts
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
