from __future__ import annotations

from importlib import import_module

__all__ = [
    "MediaHelpNotifyPayload",
    "build_mediahelp_notification",
]

_EXPORT_MAP = {
    "MediaHelpNotifyPayload": ".models",
    "build_mediahelp_notification": ".format",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
