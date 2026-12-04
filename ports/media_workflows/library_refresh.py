"""Library refresh delivery interface."""

from typing import Protocol

from domain.media_workflows.delivery import DeliveryEvent, RefreshReceipt


class LibraryRefreshPort(Protocol):
    async def refresh_library(self, event: DeliveryEvent) -> RefreshReceipt: ...
