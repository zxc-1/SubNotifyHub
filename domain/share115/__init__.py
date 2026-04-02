"""Pure 115 share URL logic (no I/O)."""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "parse_share_url",
    "normalize_share_host",
    "default_share_host",
    "pick_share_host_from_url",
    "build_share_url",
]


def _url_module():
    return import_module(".url", __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_url_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
