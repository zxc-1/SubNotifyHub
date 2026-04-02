"""Telegram notifier internals.

This package splits the Telegram notifier implementation into clear
responsibilities so changes are easier to review and test.
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    "TelegramNotifier",
]


def _telegram_notifier_module():
    return import_module(".telegram_notifier", __name__)


def __getattr__(name: str):
    if name == "TelegramNotifier":
        return _telegram_notifier_module().TelegramNotifier
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
