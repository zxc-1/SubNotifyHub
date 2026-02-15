"""Telegram notifier internals.

This package splits the Telegram notifier implementation into clear
responsibilities so changes are easier to review and test.
"""

from .telegram_notifier import TelegramNotifier as TelegramNotifier

__all__ = [
    "TelegramNotifier",
]
