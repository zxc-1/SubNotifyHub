"""Bot-specific managed background services.

These services are part of the Telegram bot *interface layer* and may depend
on bot internals (tg_bot.*). They must NOT live under :mod:`core`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import tg_polling_service as _tg_polling_service

    TgPollingService = _tg_polling_service.TgPollingService

__all__ = ["TgPollingService"]


def _tg_polling_service_module():
    return import_module(".tg_polling_service", __name__)


def __getattr__(name: str):
    if name == "TgPollingService":
        return _tg_polling_service_module().TgPollingService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
