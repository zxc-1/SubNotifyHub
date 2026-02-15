"""Telegram notifier (thin shim).

Historically, this module contained a large, monolithic implementation.
In v1.6.12.37 it was split by responsibilities into ``notifier.telegram.*``.

We keep this file as a stable import path for:
 - registry builtins import (``from notifier.notifiers import telegram``)
 - unit tests importing formatting helpers
"""

from __future__ import annotations

# Backward-compatible exports used by tests.
from notifier.telegram.telegram_format import (  # noqa: F401
    _extract_md_text_links_external_only,
    _to_tg_entities,
)

# Ensure the notifier class is registered via @register("telegram") on import.
from notifier.telegram.telegram_notifier import TelegramNotifier  # noqa: F401
