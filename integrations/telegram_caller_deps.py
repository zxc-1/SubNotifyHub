"""Inject the Telegram Bot API caller into a notifier registry.

Shared by startup wiring (bootstrap.bootstrap_wiring) and config hot reload
(services.runtime.usecases), so both inject the same caller under the same keys.
The registry is duck-typed (anything with ``set_deps(**deps)``); integrations
must not import notifier.
"""

from __future__ import annotations

from typing import Any

from integrations.telegram_client import TelegramBotCaller


def inject_telegram_caller(registry: Any, settings: Any) -> bool:
    """Build a caller from TG_BOT_TOKEN and inject it; return False when no token is set."""
    token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if not token:
        return False
    caller = TelegramBotCaller(token=token, timeout=20.0)
    # Provide multiple keys for compatibility with different notifiers.
    registry.set_deps(tg=caller, telegram=caller, telegram_caller=caller, tg_caller=caller)
    return True


__all__ = ["inject_telegram_caller"]
