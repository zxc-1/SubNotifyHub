"""Bot-specific managed background services.

These services are part of the Telegram bot *interface layer* and may depend
on bot internals (tg_bot.*). They must NOT live under :mod:`core`.
"""

from .tg_polling_service import TgPollingService

__all__ = ["TgPollingService"]
