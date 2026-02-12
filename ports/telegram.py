from __future__ import annotations

"""Telegram port definitions.

New code should depend on this protocol instead of importing concrete Telegram
API helpers directly. Concrete adapters live in :mod:`integrations.telegram_client`.
"""

from typing import Any, Mapping, Protocol, runtime_checkable


@runtime_checkable
class TelegramCaller(Protocol):
    async def call_json(
        self,
        method: str,
        *,
        params: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
    ) -> Any:
        """Call Telegram Bot API and return decoded JSON."""
        ...
