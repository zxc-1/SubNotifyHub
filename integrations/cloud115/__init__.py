"""Cloud115 integration.

This package contains the 115.com integration pieces:

- ``integrations.cloud115.client``: API client wrapper
- ``integrations.cloud115.qrcode``: QR login helpers
- ``integrations.cloud115.health``: cookie healthcheck loop

Prefer importing from the specific submodule for clarity.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .client import Cloud115Client as Cloud115Client
    from .client import Cloud115Item as Cloud115Item

__all__ = ["Cloud115Client", "Cloud115Item"]


def _client_module():
    return import_module(".client", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_client_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
