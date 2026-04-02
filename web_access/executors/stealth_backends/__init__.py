from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import BaseStealthBackend

_DEFAULT_STEALTH_BACKEND = "undetected_chromedriver"


def build_stealth_backend(name: str | None = None, *, base_ctx: dict | None = None) -> BaseStealthBackend:
    backend = name or _DEFAULT_STEALTH_BACKEND
    if backend == "cloakbrowser":
        return _cloak_backend_module().CloakBrowserStealthBackend(base_ctx=base_ctx)
    if backend == "undetected_chromedriver":
        return _uc_backend_module().UndetectedChromedriverBackend(base_ctx=base_ctx)
    raise ValueError(f"Unknown stealth backend: {backend}")


__all__ = [
    "BaseStealthBackend",
    "CloakBrowserStealthBackend",
    "UndetectedChromedriverBackend",
    "StealthRunResult",
    "build_stealth_backend",
]


def _base_module():
    return import_module(".base", __name__)


def _cloak_backend_module():
    return import_module(".cloak_backend", __name__)


def _uc_backend_module():
    return import_module(".uc_backend", __name__)


def __getattr__(name: str):
    if name in {"BaseStealthBackend", "StealthRunResult"}:
        return getattr(_base_module(), name)
    if name == "CloakBrowserStealthBackend":
        return _cloak_backend_module().CloakBrowserStealthBackend
    if name == "UndetectedChromedriverBackend":
        return _uc_backend_module().UndetectedChromedriverBackend
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
