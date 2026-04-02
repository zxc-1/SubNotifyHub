"""Admin authentication service."""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "AdminAuthUsecase",
    "get_admin_auth_usecase",
]


def _usecases_module():
    return import_module(".usecases", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_usecases_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
