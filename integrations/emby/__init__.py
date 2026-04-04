"""Emby integration helpers."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import client as _client

    EmbyClient = _client.EmbyClient

__all__ = [
    "EmbyClient",
]


def _client_module():
    return import_module(".client", __name__)


def __getattr__(name: str):
    if name == "EmbyClient":
        return _client_module().EmbyClient
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
